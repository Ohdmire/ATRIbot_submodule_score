from fastapi import FastAPI
from contextlib import asynccontextmanager
from apscheduler.schedulers.asyncio import AsyncIOScheduler
import aiohttp
import uvicorn
from api import refresh_token,job_get_pr_info,job_record_user_daily
from table import (
    get_all_users_id,
    pull_remote_score_to_local,
    pull_remote_unrankscore_to_local,
    push_spush_to_remote,
    push_uspush_to_remote,
    sync_remote_bind_to_local,
    sync_user_daily_bidirectional,
)
import logging

scheduler = AsyncIOScheduler()

# 设置日志级别和格式
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

async def check_url_status(url: str):
    try:
        async with aiohttp.ClientSession as session:
            response = await session.get(url)
            return response.status == 200
    except Exception as e:
        print(f"Error checking URL: {e}")
        return False

def on_failure_action():
    print("URL check failed! Taking action...")

async def scheduled_task(url: str):
    if not await check_url_status(url):
        on_failure_action()

def job_refresh_token():
    refresh_token()


@asynccontextmanager
async def app_lifespan(app: FastAPI):
    logging.info("亚托莉子模块，启动")
    # 添加定时任务，每60秒执行一次
    scheduler.add_job(refresh_token, 'interval', seconds=3600)
    scheduler.add_job(fetch_all_user_scores, 'cron', hour='2,6,10,14,18,22', minute=0)
    scheduler.add_job(record_all_user_daily, 'cron', hour=4, minute=0)
    scheduler.add_job(sync_user_daily, 'cron', hour=4, minute=15)
    scheduler.add_job(sync_scores_with_remote, 'cron', hour=5, minute=0)
    scheduler.add_job(sync, 'cron', hour='7,15,23')
    scheduler.start()
    yield
    # 关闭调度器
    scheduler.shutdown()
    logging.info("亚托莉子模块，关闭")

app = FastAPI(lifespan=app_lifespan)

@app.api_route("/trigger", methods=["GET", "POST"])
async def fetch_all_user_scores():
    users_list = get_all_users_id()
    await job_get_pr_info(users_list)
    logging.info("已执行抓取操作（写入本地 score/unrankscore 及 spush/uspush 队列）")
    return 'finished'


@app.api_route("/sync_scores", methods=["GET", "POST"])
async def sync_scores_with_remote():
    result1 = push_spush_to_remote()
    logging.info(f"已推送 spush 表到 Remote score: {result1}")
    result2 = push_uspush_to_remote()
    logging.info(f"已推送 uspush 表到 Remote unrankscore: {result2}")
    result3 = pull_remote_unrankscore_to_local()
    logging.info(f"已拉取 Remote unrankscore 到本地: {result3}")
    return {
        "score_push": result1,
        "unrankscore_push": result2,
        "unrankscore_pull": result3,
    }


@app.api_route("/pull_score", methods=["GET", "POST"])
async def pull_score():
    result = pull_remote_score_to_local()
    logging.info(f"已手动拉取 Remote score 到本地: {result}")
    return result

@app.api_route("/sync", methods=["GET", "POST"])
async def sync():
    result = sync_remote_bind_to_local()
    logging.info("已同步bind表")
    return result


@app.api_route("/trigger_user_daily", methods=["GET", "POST"])
async def record_all_user_daily():
    users_list = get_all_users_id()
    await job_record_user_daily(users_list)
    logging.info(f"已记录 {len(users_list)} 位绑定用户的昨日 statistics 到 user_daily")
    return 'finished'


@app.api_route("/sync_user_daily", methods=["GET", "POST"])
async def sync_user_daily():
    result = sync_user_daily_bidirectional()
    logging.info(f"已双向同步 user_daily: {result}")
    return result

if __name__ == '__main__':
    uvicorn.run('main:app', host='0.0.0.0', port=8009, reload=True, timeout_keep_alive=120)
