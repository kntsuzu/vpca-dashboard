"""
scheduler.py - 自動スクリーニングスケジューラ

毎日15:35に日経225全銘柄のフルスクリーニングを自動実行する。
APSchedulerを使用してFlaskと同プロセスで動作。
"""

import logging
from datetime import datetime

logger = logging.getLogger(__name__)


def init_scheduler(app, run_analysis_fn):
    """
    APSchedulerを初期化してFlaskアプリに統合する。

    Args:
        app: Flaskアプリインスタンス
        run_analysis_fn: フルスクリーニング実行関数
    """
    try:
        from apscheduler.schedulers.background import BackgroundScheduler
        from apscheduler.triggers.cron import CronTrigger
    except ImportError:
        logger.warning("APScheduler未インストール。pip install apscheduler で導入してください。")
        logger.warning("自動スクリーニングは無効です。")
        return None

    scheduler = BackgroundScheduler(
        timezone="Asia/Tokyo",
        job_defaults={"coalesce": True, "max_instances": 1},
    )

    def scheduled_full_analysis():
        """スケジュール実行: フルスクリーニング"""
        logger.info("=" * 50)
        logger.info(f"📅 定時スクリーニング開始: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        logger.info("=" * 50)
        try:
            with app.app_context():
                run_analysis_fn(quick=False)
            logger.info("✅ 定時スクリーニング完了")
        except Exception as e:
            logger.error(f"❌ 定時スクリーニングエラー: {e}")

    # 毎日平日15:35に実行（市場終了15:30の5分後）
    scheduler.add_job(
        scheduled_full_analysis,
        trigger=CronTrigger(
            day_of_week="mon-fri",
            hour=15,
            minute=35,
            timezone="Asia/Tokyo",
        ),
        id="daily_screening",
        name="日経225 定時スクリーニング (15:35)",
    )

    scheduler.start()
    logger.info("📅 スケジューラ起動: 毎日平日 15:35 にフルスクリーニングを実行")

    # 次回実行時刻をログ
    job = scheduler.get_job("daily_screening")
    if job and job.next_run_time:
        logger.info(f"📅 次回実行: {job.next_run_time.strftime('%Y-%m-%d %H:%M:%S')}")

    return scheduler


def get_next_run_time(scheduler) -> str | None:
    """次回スクリーニング実行時刻を取得する。"""
    if scheduler is None:
        return None
    try:
        job = scheduler.get_job("daily_screening")
        if job and job.next_run_time:
            return job.next_run_time.strftime("%Y-%m-%d %H:%M")
    except Exception:
        pass
    return None
