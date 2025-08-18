import unittest
import logging
import tempfile

from shard.logging_config import (
    configure_logging_for_tenant_with_dict,
    namespace_logging_dict_config,
)


class NamespaceLoggingDictConfigCase(unittest.TestCase):
    """
    Test `namespace_logging_dict_config`
    """

    def test_namespace_formatters(self):
        log_config = {
            "version": 1,
            "formatters": {"simple": {"format": "%(message)s"}},
        }
        new_log_config = namespace_logging_dict_config(
            namespace="ns", log_config=log_config
        )
        self.assertDictEqual(
            new_log_config["formatters"],
            {"ns.simple": {"format": "%(message)s"}},
        )

    def test_namespace_filters(self):
        log_config = {
            "version": 1,
            "filters": {"only_x": {"()": "path.to.OnlyXFilter", "x": "foo"}},
        }
        new_log_config = namespace_logging_dict_config(
            namespace="ns", log_config=log_config
        )
        self.assertDictEqual(
            new_log_config["filters"],
            {"ns.only_x": {"()": "path.to.OnlyXFilter", "x": "foo"}},
        )

    def test_namespace_handlers(self):
        log_config = {
            "version": 1,
            "handlers": {"console": {"class": "logging.StreamHandler"}},
        }
        new_log_config = namespace_logging_dict_config(
            namespace="ns", log_config=log_config
        )
        self.assertDictEqual(
            new_log_config["handlers"],
            {"ns.console": {"class": "logging.StreamHandler"}},
        )

    def test_replace_references_in_handler(self):
        log_config = {
            "version": 1,
            "formatters": {"simple": {"format": "%(message)s"}},
            "filters": {"only_x": {"()": "path.to.OnlyXFilter", "x": "foo"}},
            "handlers": {
                "console": {
                    "class": "logging.StreamHandler",
                    "formatter": "simple",
                    "filters": ["only_x"],
                }
            },
        }
        new_log_config = namespace_logging_dict_config(
            namespace="ns", log_config=log_config
        )
        self.assertDictEqual(
            new_log_config["handlers"],
            {
                "ns.console": {
                    "class": "logging.StreamHandler",
                    "formatter": "ns.simple",
                    "filters": ["ns.only_x"],
                }
            },
        )

    def test_replace_references_in_loggers(self):
        log_config = {
            "version": 1,
            "filters": {"only_x": {"()": "path.to.OnlyXFilter", "x": "foo"}},
            "handlers": {
                "console": {
                    "class": "logging.StreamHandler",
                }
            },
            "loggers": {
                "myapp": {
                    "level": "DEBUG",
                    "handlers": ["console"],
                    "filters": ["only_x"],
                }
            },
        }
        new_log_config = namespace_logging_dict_config(
            namespace="ns", log_config=log_config
        )
        self.assertDictEqual(
            new_log_config["loggers"],
            {
                "myapp": {
                    "level": "DEBUG",
                    "handlers": ["ns.console"],
                    "filters": ["ns.only_x"],
                }
            },
        )

    def test_replace_references_in_root(self):
        log_config = {
            "version": 1,
            "filters": {"only_x": {"()": "path.to.OnlyXFilter", "x": "foo"}},
            "handlers": {
                "console": {
                    "class": "logging.StreamHandler",
                }
            },
            "root": {
                "level": "DEBUG",
                "handlers": ["console"],
                "filters": ["only_x"],
            },
        }
        new_log_config = namespace_logging_dict_config(
            namespace="ns", log_config=log_config
        )
        self.assertDictEqual(
            new_log_config["root"],
            {
                "level": "DEBUG",
                "handlers": ["ns.console"],
                "filters": ["ns.only_x"],
            },
        )


class ConfigureLoggingForTenantCase(unittest.TestCase):
    """
    Test `namespace_logging_dict_config`
    """

    def test_per_tenant_handlers(self):
        """
        Test that each tenant can use the same log configuration but end up with their
        own handlers.
        """
        with (
            tempfile.NamedTemporaryFile(buffering=0) as log_file1,
            tempfile.NamedTemporaryFile(buffering=0) as log_file2,
        ):
            base_log_config = {
                "version": 1,
                "formatters": {"simple": {"format": "%(message)s"}},
                "loggers": {
                    "foo": {
                        "level": "DEBUG",
                    }
                },
                "root": {
                    "level": "INFO",
                    "handlers": ["file"],
                },
                "disable_existing_loggers": False,
            }
            configure_logging_for_tenant_with_dict(
                server_name="server1",
                log_config={
                    **base_log_config,
                    "handlers": {
                        "file": {
                            "class": "logging.FileHandler",
                            "formatter": "simple",
                            "filename": log_file1.name,
                        }
                    },
                },
            )
            configure_logging_for_tenant_with_dict(
                server_name="server2",
                log_config={
                    **base_log_config,
                    "handlers": {
                        "file": {
                            "class": "logging.FileHandler",
                            "formatter": "simple",
                            "filename": log_file2.name,
                        }
                    },
                },
            )

            root_logger = logging.getLogger()
            root_logger.info("root info")

            foo_logger = logging.getLogger("foo")
            foo_logger.info("foo info")

            log_file1.flush()
            log_file1.seek(0)
            lines = [
                line.decode("utf-8").strip(" \t\n\r") for line in log_file1.readlines()
            ]
            self.assertEqual(lines, ["root info", "foo info"])

            log_file2.flush()
            log_file2.seek(0)
            lines = [
                line.decode("utf-8").strip(" \t\n\r") for line in log_file2.readlines()
            ]
            self.assertEqual(lines, ["root info", "foo info"])


def main():
    unittest.main()


if __name__ == "__main__":
    main()
