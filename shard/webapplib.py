# webapplib.py
import logging
import time

logger = logging.getLogger(__name__)


def useful():
    # Just a representative event logged from the library
    logger.error("error from webapplib!")
    logger.warning("warning from webapplib!")
    logger.info("info from webapplib!")
    logger.debug("debug from webapplib!")
    # Just sleep for a bit so other threads get to run
    time.sleep(0.01)
