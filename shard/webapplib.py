# webapplib.py
import logging
import time

logger = logging.getLogger(__name__)

foo_logger = logger.getChild("foo")
bar_logger = logger.getChild("bar")
baz_logger = logger.getChild("baz")


def useful():
    # Just a representative event logged from the library
    logger.debug("Hello from webapplib!")
    foo_logger.debug("foo")
    bar_logger.debug("bar")
    baz_logger.debug("baz")
    # Just sleep for a bit to simulate some work being done
    time.sleep(0.01)
