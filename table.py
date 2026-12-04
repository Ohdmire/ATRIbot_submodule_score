from datetime import datetime, timedelta, timezone
from fastapi import HTTPException
from pymongo import MongoClient, UpdateOne
from config import remote_mongodb_uri,local_mongodb_uri
import logging

BEIJING_TZ = timezone(timedelta(hours=8))

# 本地 MongoDB 配置
LOCAL_MONGO_URI = local_mongodb_uri
LOCAL_DB_NAME = "osu"
LOCAL_COLLECTION_UNRANKSCORE = "unrankscore"
LOCAL_COLLECTION_BIND = "bind"
LOCAL_COLLECTION_RANKSCORE = "score"
LOCAL_COLLECTION_USPUSH = "uspush"
LOCAL_COLLECTION_USER_DAILY = "user_daily"

# 远程 MongoDB 配置
REMOTE_MONGO_URI = remote_mongodb_uri
REMOTE_DB_NAME = "osu"
REMOTE_COLLECTION_BIND = "bind"
REMOTE_COLLECTION_UNRANKSCORE = "unrankscore"
REMOTE_COLLECTION_USER_DAILY = "user_daily"

# 初始化本地和远程 MongoDB 连接
local_client = MongoClient(LOCAL_MONGO_URI)
local_db = local_client[LOCAL_DB_NAME]
local_collection_unrankscore = local_db[LOCAL_COLLECTION_UNRANKSCORE]
local_collection_bind = local_db[LOCAL_COLLECTION_BIND]
local_collection_rankscore = local_db[LOCAL_COLLECTION_RANKSCORE]
local_collection_uspush = local_db[LOCAL_COLLECTION_USPUSH]
local_collection_user_daily = local_db[LOCAL_COLLECTION_USER_DAILY]

remote_client = MongoClient(REMOTE_MONGO_URI)
remote_db = remote_client[REMOTE_DB_NAME]
remote_collection_bind = remote_db[REMOTE_COLLECTION_BIND]
remote_collection_unrankscore= remote_db[REMOTE_COLLECTION_UNRANKSCORE]
remote_collection_user_daily = remote_db[REMOTE_COLLECTION_USER_DAILY]


def sync_remote_bind_to_local():
    try:
        # 从远程 MongoDB 获取所有 bind 文档
        remote_bind_docs = remote_collection_bind.find()

        # 遍历远程文档
        for doc in remote_bind_docs:
            doc.pop('_id', None) # 清除可能冲突的字段

            # 检查本地是否存在相同 id 的文档
            local_doc = local_collection_bind.find_one({"id": doc["id"]})

            if local_doc:
                # 如果存在，更新本地文档
                local_collection_bind.update_one({"id": doc["id"]}, {"$set": doc})
            else:
                # 如果不存在，插入新文档
                local_collection_bind.insert_one(doc)

        return {"status": "success", "message": "Sync completed successfully."}

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"An error occurred: {str(e)}")

def pull_remote_unrankscore_to_local():

    count_unrankscore_pulled = 0
    try:

        # 批量获取本地ID
        local_ids = list(local_collection_unrankscore.distinct("id"))
        
        # 返回不在本地 在远程的score id
        to_insert_ids = list(remote_collection_unrankscore.distinct(
            "id", {"id": {"$nin": local_ids}}
        ))
        for i in to_insert_ids:
            new_doc = remote_collection_unrankscore.find_one({"id": i})
            new_doc.pop('_id', None) # 清除可能冲突的字段
            local_collection_unrankscore.update_one({"id":new_doc["id"]},{"$set": new_doc},upsert=True)
            count_unrankscore_pulled +=1

        return {"status": "success", "message": "Pull remote successfully.","data":count_unrankscore_pulled}
    
    except Exception as e:
        logging.error(e)
        raise HTTPException(status_code=500, detail=f"An error occurred: {str(e)}")

def push_uspush_to_remote():

    count_unrankscore_pushed = 0

    try:

        # 批量获取远程ID
        remote_ids = list(remote_collection_unrankscore.distinct("id"))

        # 返回不在远程的所有来自local_uspush的score id
        to_push_ids = list(local_collection_uspush.distinct(
            "id", {"id": {"$nin": remote_ids}}
        ))
        for i in to_push_ids:
            new_doc = local_collection_uspush.find_one({"id": i})
            new_doc.pop('_id', None) # 清除可能冲突的字段
            remote_collection_unrankscore.update_one({"id":new_doc["id"]},{"$set": new_doc},upsert=True)
            count_unrankscore_pushed +=1

        # 最后没有任何问题drop掉待push的表
        local_collection_uspush.delete_many({})

        return {"status": "success", "message": "Sync to Remote completed successfully.","data":count_unrankscore_pushed}

    except Exception as e:
        logging.error(e)
        raise HTTPException(status_code=500, detail=f"An error occurred: {str(e)}")


def get_all_users_id() -> list:

    users = local_collection_bind.find()
    return list(dict.fromkeys(user["user_id"] for user in users if user.get("user_id")))

def write_to_ranked_socre(data):
    local_collection_rankscore.update_one({"id":data["id"]},{"$set": data},upsert=True)

def write_to_unranked_score(data):
    local_collection_unrankscore.update_one({"id":data["id"]},{"$set": data},upsert=True)

def write_score_to_us_push_db(data):
    local_collection_uspush.update_one({"id":data["id"]},{"$set": data},upsert=True)

def write_score_to_db(datas):
    if not isinstance(datas, list):
        return

    for data in datas:
        if not isinstance(data, dict):
            continue
        beatmap = data.get("beatmap") if isinstance(data.get("beatmap"), dict) else {}
        if "beatmap_id" not in data and beatmap.get("id") is not None:
            data["beatmap_id"] = beatmap.get("id")
        if beatmap.get("ranked") in {1, 2, 4}:
            write_to_ranked_socre(data)
        else:
            write_to_unranked_score(data)
            write_score_to_us_push_db(data)


def write_user_daily_to_db(userdata, date_str=None):
    if not isinstance(userdata, dict) or not userdata.get("id"):
        return
    now = datetime.now(BEIJING_TZ)
    if date_str is None:
        date_str = (now - timedelta(days=1)).strftime("%Y-%m-%d")

    doc = {
        "user_id": userdata["id"],
        "username": userdata.get("username"),
        "date": date_str,
        "updated_at": now.isoformat(),
        "statistics": userdata.get("statistics") or {},
    }
    local_collection_user_daily.update_one(
        {"user_id": userdata["id"], "date": date_str},
        {"$set": doc},
        upsert=True,
    )


def _load_user_daily_keys(collection):
    return {
        (doc["user_id"], doc["date"])
        for doc in collection.find({}, {"_id": 0, "user_id": 1, "date": 1})
        if doc.get("user_id") is not None and doc.get("date")
    }


def _copy_missing_user_daily(src_col, dst_col, missing_keys):
    if not missing_keys:
        return 0
    ops = []
    # 按日期分批查询，避免单条 $or 过大
    by_date = {}
    for uid, date_str in missing_keys:
        by_date.setdefault(date_str, []).append(uid)

    for date_str, uids in by_date.items():
        for doc in src_col.find({"date": date_str, "user_id": {"$in": uids}}):
            doc = dict(doc)
            doc.pop("_id", None)
            ops.append(
                UpdateOne(
                    {"user_id": doc["user_id"], "date": doc["date"]},
                    {"$setOnInsert": doc},
                    upsert=True,
                )
            )
    if ops:
        dst_col.bulk_write(ops)
    return len(ops)


def sync_user_daily_bidirectional():
    try:
        local_keys = _load_user_daily_keys(local_collection_user_daily)
        remote_keys = _load_user_daily_keys(remote_collection_user_daily)

        missing_in_remote = local_keys - remote_keys
        missing_in_local = remote_keys - local_keys

        pushed = _copy_missing_user_daily(
            local_collection_user_daily, remote_collection_user_daily, missing_in_remote
        )
        pulled = _copy_missing_user_daily(
            remote_collection_user_daily, local_collection_user_daily, missing_in_local
        )

        return {
            "status": "success",
            "pushed_to_remote": pushed,
            "pulled_to_local": pulled,
        }
    except Exception as e:
        logging.error(e)
        raise HTTPException(status_code=500, detail=f"An error occurred: {str(e)}")





