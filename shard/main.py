# main.py
from typing import Any, Dict, Optional
import argparse
from contextvars import ContextVar
import logging
import os
from random import choice
import shard.webapplib as webapplib

# import threading
from shard.logging_config import configure_logging_for_tenant, using_server_name

logger = logging.getLogger(__name__)
root = logging.getLogger()
root.setLevel(logging.DEBUG)


class Request:
    """
    A simple dummy request class which just holds dummy HTTP request method,
    client IP address and client username
    """

    def __init__(self, method, ip, user):
        self.method = method
        self.ip = ip
        self.user = user


# A dummy set of requests which will be used in the simulation - we'll just pick
# from this list randomly. Note that all GET requests are from 192.168.2.XXX
# addresses, whereas POST requests are from 192.16.3.XXX addresses. Three users
# are represented in the sample requests.

REQUESTS = [
    Request("GET", "192.168.2.20", "jim"),
    Request("POST", "192.168.3.20", "fred"),
    Request("GET", "192.168.2.21", "sheila"),
    Request("POST", "192.168.3.21", "jim"),
    Request("GET", "192.168.2.22", "fred"),
    Request("POST", "192.168.3.22", "sheila"),
]

# Note that the format string includes references to request context information
# such as HTTP method, client IP and username

formatter = logging.Formatter(
    "%(server_name)s %(name)-15s %(user)-6s %(ip)s %(levelname)-7s %(method)-4s %(message)s"
)

# Create our context variables. These will be filled at the start of request
# processing, and used in the logging that happens during that processing

ctx_request: ContextVar = ContextVar("request")


class RequestContextLoggingFilter(logging.Filter):
    """
    A filter which injects request information into logs
    """

    def filter(self, record):
        request = ctx_request.get()
        record.method = request.method
        record.ip = request.ip
        record.user = request.user
        return True


class WebApp:
    """
    A dummy web application class which has its own handler and filter for a
    webapp-specific log.
    """

    def __init__(self, name: str, log_config_path: str):
        self.name = name

        if log_config_path is not None:
            configure_logging_for_tenant(self.name, log_config_path)

        self.num_requests = 0

    def process_request(self, request):
        """
        This is the dummy method for processing a request. It's called on a
        different thread for every request. We store the context information into
        the context vars before doing anything else.
        """
        with using_server_name(self.name):
            ctx_request.set(request)
            self.num_requests += 1
            logger.debug("Request processing started")
            webapplib.useful()
            logger.debug("Request processing finished")


def main():
    program_name = os.path.splitext(os.path.basename(__file__))[0]
    arg_parser = argparse.ArgumentParser(
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
        prog=program_name,
        description="Simulate a couple of web "
        "applications handling some "
        "requests, showing how request "
        "context can be used to "
        "populate logs",
    )
    arg_parser.add_argument(
        "--count", "-c", type=int, default=100, help="How many requests to simulate"
    )
    options = arg_parser.parse_args()

    # We add a log record factory that runs all messages through the
    # `RequestContextLoggingFilter` so each log has some information about the request.
    log_context_filter = RequestContextLoggingFilter()
    old_factory = logging.getLogRecordFactory()

    def log_record_factory(*args: Any, **kwargs: Any) -> logging.LogRecord:
        record = old_factory(*args, **kwargs)
        log_context_filter.filter(record)
        return record

    logging.setLogRecordFactory(log_record_factory)

    # Create the dummy webapps and put them in a list which we can use to select
    # from randomly
    app1 = WebApp("app1", log_config_path="app1.logging-config.yml")
    app2 = WebApp("app2", log_config_path="app2.logging-config.yml")
    apps = [app1, app2]
    # threads = []
    # Add a common handler which will capture all events (just for demonstration and
    # reference)
    handler = logging.FileHandler("app.log", "w")
    handler.setFormatter(formatter)
    root.addHandler(handler)

    # Generate calls to process requests
    for i in range(options.count):
        try:
            # Pick an app at random and a request for it to process
            app = choice(apps)
            request = choice(REQUESTS)
            # Process the request in its own thread
            # t = threading.Thread(target=app.process_request, args=(request,))
            # threads.append(t)
            # t.start()
            app.process_request(request)
        except KeyboardInterrupt:
            break

    # Wait for the threads to terminate
    # for t in threads:
    #     t.join()

    for app in apps:
        print("%s processed %s requests" % (app.name, app.num_requests))


if __name__ == "__main__":
    main()
