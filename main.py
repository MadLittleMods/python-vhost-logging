# main.py
from typing import Dict
import argparse
import itertools
from contextvars import ContextVar
import logging
import logging.config
import os
from random import choice
import threading
import webapplib
import yaml
import copy

logger = logging.getLogger(__name__)
root = logging.getLogger()
root.setLevel(logging.DEBUG)

MULTI_TENANT_CONFIG_EXPLANATION = (
    "This is a restriction because it's possible to configure multiple homeserver "
    "tenants and we explicitly fail rather than silently ignoring your value."
)


def _namespace_logging_dict_config(namespace: str, log_config: Dict) -> Dict:
    """
    Namespace all of the `formatters`, `filters`, and `handlers` by prefixing the name with
    the given namespace string.

    Args:
        namespace: String to prefix all `formatters`, `filters`, and `handlers` with
        log_config: The logging config dict to work with

    Returns:
        A new logging config dict
    """
    new_log_config = {}

    # Namespace the filters, handlers, and formatters
    unprefixed_config_lookup_map = Dict[str, Dict[str, str]] = {}
    for key in (
        # Do formatters first - they don't refer to anything else
        "formatters",
        # Next, do filters - they don't refer to anything else, either
        "filters",
        "handlers",
    ):
        if key in log_config:
            new_log_config[key] = {}
            for name, value in log_config[key].items():
                # Prefix with the `namespace`
                new_name = f"{namespace}.{name}"
                # Take a deep-copy so we can mutate it without affecting the original
                new_log_config[key][new_name] = copy.deepcopy(value)

                # Keep track of the original name so that we can update references
                unprefixed_config_lookup_map.setdefault(key, {})[name] = new_name

    # Update the references to the `formatters`, `filters` in the `handlers`
    if "handlers" in log_config:
        for handler_name, handler in log_config["handlers"]:
            if "formatter" in handler:
                # Update the formatter name
                new_log_config["handlers"][handler_name]["formatter"] = (
                    unprefixed_config_lookup_map["formatters"].get(
                        handler["formatter"], handler["formatter"]
                    )
                )
            if "filters" in handler:
                # Update the filter names
                new_log_config["handlers"][handler_name]["filters"] = [
                    unprefixed_config_lookup_map["filters"].get(
                        filter_name, filter_name
                    )
                    for filter_name in handler["filters"]
                ]

    # Update the references to the `filters` and `handlers` in the `loggers`, and `root`
    for logger_key in ("loggers", "root"):
        if logger_key in log_config:
            # Take a deep-copy so we can mutate it without affecting the original
            new_log_config[logger_key] = copy.deepcopy(log_config[logger_key])
            for logger_name, logger in log_config[logger_key].items():
                if "handlers" in logger:
                    # Update the handler names
                    new_log_config[logger_key][logger_name]["handlers"] = [
                        unprefixed_config_lookup_map["handlers"].get(
                            handler_name, handler_name
                        )
                        for handler_name in logger["handlers"]
                    ]

                if "filters" in logger:
                    # Update the filter names
                    new_log_config[logger_key][logger_name]["filters"] = [
                        unprefixed_config_lookup_map["filters"].get(
                            filter_name, filter_name
                        )
                        for filter_name in logger["filters"]
                    ]


# TODO: We probably have to use `instance_id` instead of `server_name` to support
# multiple workers being in the same Python process
logger_name_to_server_name_to_log_level_map: Dict[str, Dict[str, int]] = {}
"""
Map from logger name to a map of server names to log levels.
"""


# TODO: When a server is deprovisioned, clean-up `formatters`, `filters`, and `handlers`
# and logger levels
# TODO: Clean up `logger_name_to_server_name_to_log_level_map` when server is deprovisioned


def _get_most_permissive_log_level(logger_name: str) -> int:
    """
    Get the most permissive lowest log level for a logger across all tenants (excluding
    `logging.NOT_SET`).

    Args:
        logger_name: The name of the logger.

    Returns:
        The most permissive log level.
    """

    min_log_level = logging.NOTSET
    for log_level in logger_name_to_server_name_to_log_level_map.get(
        logger_name, {}
    ).values():
        # If we find the lowest log level, we can short-cut and return that directly
        if log_level == logging.DEBUG:
            min_log_level = logging.DEBUG
            break
        # We ignore `logging.NOTSET` as that equates to no logging whereas we want to
        # find the level with the most logging out of all of the servers.
        elif log_level != logging.NOTSET:
            min_log_level = max(min_log_level, log_level)

    return min_log_level


def configure_logging_for_tenant(server_name: str, log_config_path: str):
    """
    Args:
        server_name: TODO
        log_config_path: The path to the logging config file to load. The file contents should
            conform to https://docs.python.org/3/library/logging.config.html#logging-config-dictschema
    """

    with open(log_config_path, "rb") as f:
        log_config = yaml.safe_load(f.read())

    if not log_config:
        logger.warning(
            "Loaded a blank logging config (%s) for %s?", log_config_path, server_name
        )

    new_log_config = {}

    # Raise if someone has configured this but we're not going to use their value
    assert not log_config.get("incremental"), (
        "Logging config must have `incremental` unset or `incremental: true`. "
        f"Found `incremental: {log_config.get('incremental')}`."
        + MULTI_TENANT_CONFIG_EXPLANATION
    )
    # We override this as we we don't want to blow away other logging config that other
    # tenants have already applied
    new_log_config["incremental"] = True

    # Raise if someone has configured this but we're not going to use their value
    assert not log_config["disable_existing_loggers"], (
        "Logging config must have `disable_existing_loggers` unset or False. "
        f"Found `disable_existing_loggers: {log_config.get('disable_existing_loggers')}`."
        + MULTI_TENANT_CONFIG_EXPLANATION
    )
    # We override this as we we don't want to blow away other loggers that other tenants
    # have already applied
    new_log_config["disable_existing_loggers"] = False

    # We have to namespace the `formatters`, `filters`, and `handlers` so that they don't
    # conflict with other tenants' logging config.
    new_log_config = _namespace_logging_dict_config(
        namespace=server_name, log_config=log_config
    )

    # We can't just pass this `incremental` config to
    # `logging.config.dictConfig(log_config)` and expect it to work as the incremental
    # merging logic (described in
    # https://docs.python.org/3/library/logging.config.html#incremental-configuration)
    # "will completely ignore any `formatters` and `filters` entries, and process only the
    # `level` settings in the `handlers` entries, and the `level` and propagate settings in
    # the `loggers` and `root` entries."
    #
    # So we must handle it ourselves. Since we know that none of the `formatters`,
    # `filters`, and `handlers` will conflict and refer to existing log config from
    # other tenants (because we namespaced it), we basically just apply the same logic
    # that `logging.config.dictConfig(log_config)` would do without clearing existing
    # handlers/loggers.
    #
    # TODO: Make sure we think about edge cases where a tenant is re-provisioned on the
    # same shard.

    logging_dict_configurator = logging.config.DictConfigurator(log_config)

    # Do `formatters` first - they don't refer to anything else
    formatter_map: Dict[str, logging.Formatter] = {}
    for name, formater_config in new_log_config.get("formatters", {}).items():
        try:
            formatter_map[name] = logging_dict_configurator.configure_formatter(
                formater_config
            )
        except Exception as e:
            raise ValueError("Unable to configure formatter %r" % name) from e
    # Next, do `filters` - they don't refer to anything else, either
    filter_map: Dict[str, logging.Filter] = {}
    for name, filter_config in new_log_config.get("filters", {}).items():
        try:
            filter_map[name] = logging_dict_configurator.configure_filter(filter_config)
        except Exception as e:
            raise ValueError("Unable to configure filter %r" % name) from e

    # Next, do `handlers` - they refer to `formatters` and `filters`.
    # As `handlers` can refer to other `handlers`, sort the keys
    # to allow a deterministic order of configuration.
    handler_map: Dict[str, logging.Handler] = {}
    deferred_handlers = []
    for name, handler_config in sorted(new_log_config.get("handlers", {}).items()):
        try:
            handler = logging_dict_configurator.configure_handler(handler_config)
            handler.name = name
            handler_map[name] = handler
        except Exception as e:
            # Necessary because a handler can refer to another handler
            if " not configured yet" in str(e.__cause__):
                deferred_handlers.append(name)
            else:
                raise ValueError("Unable to configure handler %r" % name) from e

    # Now do `handlers` that were deferred
    for name in deferred_handlers:
        try:
            handler_config = new_log_config.get("handlers", {})[name]
            handler = logging_dict_configurator.configure_handler(handler_config)
            handler.name = name
            handler_map[name] = handler
        except Exception as e:
            raise ValueError("Unable to configure handler %r" % name) from e

    # Next, do `loggers` and `root` - they refer to `handlers` and `filters`.
    #
    # Since `loggers` are shared across all tenants, we have to take the superset of the
    # log-level. That means if a logger is configured at `DEBUG` for one tenant and
    # `INFO` for another, we need to use `DEBUG` for both. We will later use a filter to
    # ensure that only the relevant log messages are passed through.
    existing_loggers = list(root.manager.loggerDict.keys())
    for name, logger_config in itertools.chain(
        new_log_config.get("loggers", {}).items(),
        [("root", new_log_config["root"]) if "root" in new_log_config else ()],
    ):
        # Keep track of the log level for each server so we can take the superset (most permissive)
        logger_name_to_server_name_to_log_level_map.setdefault(name, {}).setdefault(
            server_name, logger_config.get("level", logging.NOTSET)
        )

        # If the logger already exists, we need to update its level
        if existing_loggers.get(name):
            existing_loggers[name].setLevel(_get_most_permissive_log_level(name))
        # Otherwise, we need to create a new logger
        else:
            # TODO: Do we need to worry about doing the extra logic in `logging.config.dictConfig(log_config)`?
            logging_dict_configurator.configure_logger(name, logger_config)

        # Since Python doesn't handle this for us for `incremental` updates, we need
        # to do it manually
        logger = logging.getLogger(name)
        if handlers := logger_config.get("handlers"):
            logging_dict_configurator.add_handlers(logger, handlers)
        if filters := logger_config.get("filters"):
            logging_dict_configurator.add_filters(logger, filters)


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
    "%(threadName)-11s %(appName)s %(name)-9s %(user)-6s %(ip)s %(method)-4s %(message)s"
)

# Create our context variables. These will be filled at the start of request
# processing, and used in the logging that happens during that processing

ctx_request = ContextVar("request")
ctx_appname = ContextVar("appname")


class InjectingFilter(logging.Filter):
    """
    A filter which injects context-specific information into logs and ensures
    that only information for a specific webapp is included in its log
    """

    def __init__(self, app):
        self.app = app

    def filter(self, record):
        request = ctx_request.get()
        record.method = request.method
        record.ip = request.ip
        record.user = request.user
        record.appName = appName = ctx_appname.get()
        return appName == self.app.name


class WebApp:
    """
    A dummy web application class which has its own handler and filter for a
    webapp-specific log.
    """

    def __init__(self, name):
        self.name = name
        handler = logging.FileHandler(name + ".log", "w")
        f = InjectingFilter(self)
        handler.setFormatter(formatter)
        handler.addFilter(f)
        root.addHandler(handler)
        self.num_requests = 0

    def process_request(self, request):
        """
        This is the dummy method for processing a request. It's called on a
        different thread for every request. We store the context information into
        the context vars before doing anything else.
        """
        ctx_request.set(request)
        ctx_appname.set(self.name)
        self.num_requests += 1
        logger.debug("Request processing started")
        webapplib.useful()
        logger.debug("Request processing finished")


def main():
    fn = os.path.splitext(os.path.basename(__file__))[0]
    adhf = argparse.ArgumentDefaultsHelpFormatter
    ap = argparse.ArgumentParser(
        formatter_class=adhf,
        prog=fn,
        description="Simulate a couple of web "
        "applications handling some "
        "requests, showing how request "
        "context can be used to "
        "populate logs",
    )
    aa = ap.add_argument
    aa("--count", "-c", type=int, default=100, help="How many requests to simulate")
    options = ap.parse_args()

    # Create the dummy webapps and put them in a list which we can use to select
    # from randomly
    app1 = WebApp("app1")
    app2 = WebApp("app2")
    apps = [app1, app2]
    # threads = []
    # Add a common handler which will capture all events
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
