from typing import Any, Dict, Generator
import logging.config
import contextlib
from contextvars import ContextVar
import copy
import itertools
import yaml

root = logging.getLogger()
logger = logging.getLogger(__name__)

MULTI_TENANT_CONFIG_EXPLANATION = (
    "This is a restriction because it's possible to configure multiple homeserver "
    "tenants and we explicitly fail rather than silently ignoring your value."
)


def namespace_logging_dict_config(namespace: str, log_config: Dict) -> Dict:
    """
    Namespace all of the `formatters`, `filters`, and `handlers` by prefixing the name with
    the given namespace string.

    Args:
        namespace: String to prefix all `formatters`, `filters`, and `handlers` with
        log_config: The logging config dict to work with. As described in
            https://docs.python.org/3/library/logging.config.html#dictionary-schema-details

    Returns:
        A new logging config dict
    """
    new_log_config: Dict[str, Any] = {}

    # Namespace the filters, handlers, and formatters
    unprefixed_config_lookup_map: Dict[str, Dict[str, str]] = {}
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
    if "handlers" in new_log_config:
        for handler_name, handler in new_log_config["handlers"].items():
            if "formatter" in handler:
                # Update the formatter name
                new_log_config["handlers"][handler_name]["formatter"] = (
                    unprefixed_config_lookup_map[
                        "formatters"
                    ].get(handler["formatter"], handler["formatter"])
                )
            if "filters" in handler:
                # Update the filter names
                new_log_config["handlers"][handler_name]["filters"] = [
                    unprefixed_config_lookup_map["filters"].get(
                        filter_name, filter_name
                    )
                    for filter_name in handler["filters"]
                ]

    # Take a deep-copy so we can mutate it without affecting the original
    if "loggers" in log_config:
        new_log_config["loggers"] = copy.deepcopy(log_config["loggers"])
    if "root" in log_config:
        new_log_config["root"] = copy.deepcopy(log_config["root"])

    # Update the references to the `filters` and `handlers` in the `loggers`, and `root`
    for logger_name, logger in itertools.chain(
        new_log_config.get("loggers", {}).items(),
        [("", new_log_config["root"])] if "root" in new_log_config else [],
    ):
        if "handlers" in logger:
            # Update the handler names
            logger["handlers"] = [
                unprefixed_config_lookup_map["handlers"].get(handler_name, handler_name)
                for handler_name in logger["handlers"]
            ]

        if "filters" in logger:
            # Update the filter names
            logger["filters"] = [
                unprefixed_config_lookup_map["filters"].get(filter_name, filter_name)
                for filter_name in logger["filters"]
            ]

    return new_log_config


# TODO: We probably have to use `instance_id` (unique ID for each server process
# instance) instead of `server_name` to support multiple workers of the same server
# being in the same Python process.
logger_name_to_server_name_to_log_level_map: Dict[str, Dict[str, int]] = {}
"""
Map from logger name to a map of server names to log levels.
"""


def cleanup_all_logging():
    """
    Clean-up all logging machinery configured across the Python instance.

    Useful for tests
    """
    # Get a list of keys before we clear out the map
    touched_logger_names = list(logger_name_to_server_name_to_log_level_map.keys())
    logger_name_to_server_name_to_log_level_map.clear()

    # Remove any `handlers`, `filters, `formatters`, and reset log levels
    for logger_name in touched_logger_names:
        logger = logging.getLogger(logger_name)
        # Shrink log levels as necessary
        logger.setLevel(_get_most_permissive_log_level_across_tenants(logger_name))

        # Remove any `handlers` (includes `formatters`), `filters` associated with this
        # server.
        #
        # We have to make a copy because we want to remove items as we iterate over the list
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
        for filter in list(logger.filters):
            logger.removeFilter(filter)


def cleanup_logging_for_tenant(server_name: str):
    """
    Clear the logging machinery configured for a specific tenant.

    Args:
        server_name: The name of the server to clear the logging configuration for.
    """
    # Clean-up `logger_name_to_server_name_to_log_level_map`
    touched_logger_names = []
    for (
        logger_name,
        server_name_to_logger_levels,
    ) in logger_name_to_server_name_to_log_level_map.items():
        previous_value = server_name_to_logger_levels.pop(server_name, None)
        # If we just removed a log level, keep track of it as we might be able to shrink log
        # level configured across the whole Python process below.
        if previous_value is not None:
            touched_logger_names.append(logger_name)

    # Remove any `handlers`, `filters, `formatters`, and reset log levels
    for logger_name in touched_logger_names:
        logger = logging.getLogger(logger_name)
        # Shrink log levels as necessary
        logger.setLevel(_get_most_permissive_log_level_across_tenants(logger_name))

        # Remove any `handlers` (includes `formatters`), `filters` associated with this
        # server
        #
        # We have to make a copy because we want to remove items as we iterate over the list
        for handler in list(logger.handlers):
            if handler.name is not None and handler.name.startswith(f"{server_name}."):
                logger.removeHandler(handler)
        for filter in list(logger.filters):
            if hasattr(filter, "name") and filter.name.startswith(f"{server_name}."):
                logger.removeFilter(filter)


def _get_most_permissive_log_level_across_tenants(logger_name: str) -> int:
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
            min_log_level = min(min_log_level, log_level)

    return min_log_level


ctx_server_name: ContextVar = ContextVar("server_name")
"""
Stores the current `server_name` for the current request context so we can include it in
logs.
"""


@contextlib.contextmanager
def using_server_name(server_name: str) -> Generator[None, None, None]:
    """
    Context manager for setting the `server_name`.

    A simple convenience wrapper for `ctx_server_name.set(server_name)`.
    """

    reset_token = ctx_server_name.set(server_name)
    try:
        yield
    finally:
        ctx_server_name.reset(reset_token)


class ServerFilter(logging.Filter):
    """
    A filter which ensures that only information for a specific server is included in
    its log.
    """

    def __init__(self, server_name: str):
        self.server_name = server_name

    def filter(self, record):
        # Only include logs for the current server
        record.server_name = ctx_server_name.get()
        if record.server_name != self.server_name:
            return False

        # Each server has its own log levels configured so we should adhere to that
        root_server_name_to_logger_levels = (
            logger_name_to_server_name_to_log_level_map.get("", {})
        )
        server_name_to_logger_levels = logger_name_to_server_name_to_log_level_map.get(
            record.name, {}
        )
        root_level = root_server_name_to_logger_levels.get(
            self.server_name, logging.NOTSET
        )
        logger_level = server_name_to_logger_levels.get(self.server_name, root_level)
        return record.levelno >= logger_level


def configure_logging_for_tenant_with_dict(
    server_name: str, log_config: Dict[str, Any]
):
    """
    Configure logging for a specific tenant using a dictionary-based configuration.

    Args:
        server_name: The server name of the tenant being configured.
        log_config: The logging config dict to work with. As described in
            https://docs.python.org/3/library/logging.config.html#dictionary-schema-details
    """
    new_log_config: Dict[str, Any] = {}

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
    new_log_config = namespace_logging_dict_config(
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

    logging_dict_configurator = logging.config.DictConfigurator(new_log_config)

    # Do `formatters` first - they don't refer to anything else
    formatter_map: Dict[str, logging.Formatter] = {}
    for name, formater_config in new_log_config.get("formatters", {}).items():
        try:
            formatter_map[name] = logging_dict_configurator.configure_formatter(
                formater_config
            )
        except Exception as e:
            raise ValueError("Unable to configure formatter %r" % name) from e
    # Keep the internal `DictConfigurator` config up-to-date. This is important so
    # future calls can reference these `formatters`
    logging_dict_configurator.config["formatters"] = formatter_map

    # Next, do `filters` - they don't refer to anything else, either
    filter_map: Dict[str, logging.Filter] = {}
    for name, filter_config in new_log_config.get("filters", {}).items():
        try:
            filter_map[name] = logging_dict_configurator.configure_filter(filter_config)
        except Exception as e:
            raise ValueError("Unable to configure filter %r" % name) from e
    # Keep the internal `DictConfigurator` config up-to-date. This is important so
    # future calls can reference these `filters`
    logging_dict_configurator.config["filters"] = filter_map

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
    # Keep the internal `DictConfigurator` config up-to-date. This is important so
    # future calls can reference these `handlers`
    logging_dict_configurator.config["handlers"] = handler_map

    # Next, do `loggers` and `root` - they refer to `handlers` and `filters`.
    #
    # Since `loggers` are shared across all tenants, we have to take the superset of the
    # log-level. That means if a logger is configured at `DEBUG` for one tenant and
    # `INFO` for another, we need to use `DEBUG` for both. We will later use a filter to
    # ensure that only the relevant log messages are passed through.
    for name, logger_config in itertools.chain(
        new_log_config.get("loggers", {}).items(),
        [("", new_log_config["root"])] if "root" in new_log_config else [],
    ):
        # Keep track of the log level for each server so we can take the superset (most permissive)
        #
        # `logging.getLevelName` does the correct thing of converting string to int like
        # we want but it was considered a mistake. Ideally, we'd use the dedicated
        # `logging.getLevelNamesMapping()` and handle the lookup ourselves but that
        # function was added in Python 3.11.
        log_level = logging.getLevelName(logger_config.get("level", "NOTSET"))
        assert isinstance(
            log_level, int
        ), "Expected log level to be converted to an integer"
        logger_name_to_server_name_to_log_level_map.setdefault(name, {}).setdefault(
            server_name, log_level
        )

        # If the logger already exists, we need to update its level
        is_root = name == ""
        existing_logger = root.manager.loggerDict.get(name) if not is_root else root
        if existing_logger is not None and not isinstance(
            existing_logger, logging.PlaceHolder
        ):
            existing_logger.setLevel(
                _get_most_permissive_log_level_across_tenants(name)
            )
        # Otherwise, we need to create a new logger
        else:
            # TODO: Do we need to worry about doing the extra logic in `logging.config.dictConfig(log_config)`?
            logging_dict_configurator.configure_logger(name, logger_config)

        # Since Python doesn't handle this for us for `incremental` updates, we need
        # to do it manually
        logger_instance = logging.getLogger(name)
        if handlers := logger_config.get("handlers"):
            logging_dict_configurator.add_handlers(logger_instance, handlers)
        if filters := logger_config.get("filters"):
            logging_dict_configurator.add_filters(logger_instance, filters)

    # Add a filter to each handler that only allows messages from the current server
    server_filter = ServerFilter(server_name=server_name)
    for handler_name, handler in handler_map.items():
        handler.addFilter(server_filter)


def configure_logging_for_tenant(server_name: str, log_config_path: str):  #
    """
    Configure logging for a specific tenant from a YAML configuration file.

    Args:
        server_name: The server name of the tenant being configured.
        log_config_path: The path to the YAML logging config file to load. The file contents should
            conform to https://docs.python.org/3/library/logging.config.html#logging-config-dictschema
    """
    with open(log_config_path, "rb") as f:
        log_config = yaml.safe_load(f.read())

    if not log_config:
        logger.warning(
            "Loaded a blank logging config (%s) for %s?", log_config_path, server_name
        )

    configure_logging_for_tenant_with_dict(
        server_name=server_name, log_config=log_config
    )
