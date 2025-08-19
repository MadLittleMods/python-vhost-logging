import unittest
import logging
import tempfile

from shard.logging_config import (
    configure_logging_for_tenant_with_dict,
    cleanup_all_logging,
    cleanup_logging_for_tenant,
    namespace_logging_dict_config,
    using_server_name,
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

    def tearDown(self):
        cleanup_all_logging()

    def test_avoid_disabling_child_loggers(self):
        """
        Test that child loggers take precedence over parent loggers when both are
        configured.
        """
        with tempfile.NamedTemporaryFile(buffering=0) as log_file1:
            configure_logging_for_tenant_with_dict(
                server_name="server1",
                log_config={
                    "version": 1,
                    "formatters": {"simple": {"format": "%(message)s"}},
                    "loggers": {
                        # Important part of the test: in the configuration source order, we
                        # explicitly enable this child logger.
                        "foo.bar": {
                            "level": "DEBUG",
                        },
                        # Important part of the test: in the configuration source order,
                        # we disable the parent logger *after* the child logger. Even
                        # though it comes after in the config, we still expect more
                        # specific child loggers to take precedence.
                        "foo": {
                            "level": "ERROR",
                        },
                    },
                    "root": {
                        "level": "NOTSET",
                        "handlers": ["file"],
                    },
                    "handlers": {
                        "file": {
                            "class": "logging.FileHandler",
                            "formatter": "simple",
                            "filename": log_file1.name,
                        }
                    },
                    "disable_existing_loggers": False,
                },
            )

            with using_server_name("server1"):
                # `foo` is configured as `ERROR`
                foo_logger = logging.getLogger("foo")
                foo_logger.error("foo error")
                foo_logger.debug("foo debug")

                # `foo.bar` is configured as `DEBUG`
                foobar_logger = foo_logger.getChild("bar")
                foobar_logger.error("foobar error")
                foobar_logger.debug("foobar debug")

                # `foo.baz` inherits from `foo` since it's not explicitly configured
                foobaz_logger = foo_logger.getChild("baz")
                foobaz_logger.error("foobaz error")
                foobaz_logger.debug("foobaz debug")

            log_file1.flush()
            log_file1.seek(0)
            lines = [
                line.decode("utf-8").strip(" \t\n\r") for line in log_file1.readlines()
            ]
            self.assertEqual(
                lines,
                [
                    # `foo` is configured as `ERROR`
                    "foo error",
                    # "foo debug",
                    # `foo.bar` is configured as `DEBUG`
                    "foobar error",
                    "foobar debug",
                    # `foo.baz` inherits from `foo` since it's not explicitly configured
                    "foobaz error",
                    # "foobaz debug",
                ],
            )

    def test_per_tenant_handlers(self):
        """
        Test that each tenant ends up with their own handlers.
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

            for ctx in (
                using_server_name("server1"),
                using_server_name("server2"),
            ):
                with ctx:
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

    def test_per_tenant_loggers(self):
        """
        Test that each tenant can configure their own set of log levels.
        """
        with (
            tempfile.NamedTemporaryFile(buffering=0) as log_file1,
            tempfile.NamedTemporaryFile(buffering=0) as log_file2,
        ):
            base_log_config = {
                "version": 1,
                "formatters": {"simple": {"format": "%(message)s"}},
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
                    "loggers": {
                        "foo": {
                            "level": "DEBUG",
                        }
                    },
                    "root": {
                        "level": "INFO",
                        "handlers": ["file"],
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
                    "loggers": {
                        "foo": {
                            "level": "INFO",
                        }
                    },
                    "root": {
                        "level": "ERROR",
                        "handlers": ["file"],
                    },
                },
            )

            for ctx in (
                using_server_name("server1"),
                using_server_name("server2"),
            ):
                with ctx:
                    root_logger = logging.getLogger()
                    root_logger.error("root error")
                    root_logger.warning("root warning")
                    root_logger.info("root info")
                    root_logger.debug("root debug")

                    foo_logger = logging.getLogger("foo")
                    foo_logger.error("foo error")
                    foo_logger.warning("foo warning")
                    foo_logger.info("foo info")
                    foo_logger.debug("foo debug")

                    bar_logger = logging.getLogger("bar")
                    bar_logger.error("bar error")
                    bar_logger.warning("bar warning")
                    bar_logger.info("bar info")
                    bar_logger.debug("bar debug")

            # server1 is configured for INFO (and DEBUG for `foo`)
            log_file1.flush()
            log_file1.seek(0)
            lines = [
                line.decode("utf-8").strip(" \t\n\r") for line in log_file1.readlines()
            ]
            self.assertEqual(
                lines,
                [
                    "root error",
                    "root warning",
                    "root info",
                    # "root debug",
                    "foo error",
                    "foo warning",
                    "foo info",
                    "foo debug",
                    "bar error",
                    "bar warning",
                    "bar info",
                    # "bar debug",
                ],
            )

            # server2 is configured for ERROR (and INFO for `foo`)
            log_file2.flush()
            log_file2.seek(0)
            lines = [
                line.decode("utf-8").strip(" \t\n\r") for line in log_file2.readlines()
            ]
            self.assertEqual(
                lines,
                [
                    "root error",
                    # "root warning",
                    # "root info",
                    # "root debug",
                    "foo error",
                    "foo warning",
                    "foo info",
                    # "foo debug",
                    "bar error",
                    # "bar warning",
                    # "bar info",
                    # "bar debug",
                ],
            )

    def test_deprovision_tenant(self):
        """
        Test that deprovisioning a tenant cleanly removes all logging configuration.
        """
        with (
            tempfile.NamedTemporaryFile(buffering=0) as log_file1,
        ):
            base_log_config = {
                "version": 1,
                "formatters": {"simple": {"format": "%(message)s"}},
                "disable_existing_loggers": False,
            }
            # Provision the the new tenant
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
                    "root": {
                        "level": "INFO",
                        "handlers": ["file"],
                    },
                },
            )

            # Deprovision the tenant
            cleanup_logging_for_tenant("server1")

            # Add a null handler so we don't see output in the tests
            root_logger = logging.getLogger()
            null_log_handler = logging.NullHandler()
            root_logger.addHandler(null_log_handler)

            # Log after deprovisioning
            with using_server_name("server1"):
                root_logger.error("root error")

            # Clean-up
            root_logger.removeHandler(null_log_handler)

            log_file1.flush()
            log_file1.seek(0)
            lines = [
                line.decode("utf-8").strip(" \t\n\r") for line in log_file1.readlines()
            ]
            # We shouldn't see any logs because we only logged things after
            # deprovisioning the tenant
            self.assertEqual(
                lines,
                [],
            )

    def test_reprovision_tenant(self):
        """
        Test that deprovisioning and re-provisioning a tenant doesn't leave behind old
        handlers, etc.
        """
        with (
            tempfile.NamedTemporaryFile(buffering=0) as log_file1,
            tempfile.NamedTemporaryFile(buffering=0) as log_file2,
        ):
            base_log_config = {
                "version": 1,
                "formatters": {"simple": {"format": "%(message)s"}},
                "disable_existing_loggers": False,
            }
            # Provision the the new tenant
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
                    "loggers": {
                        "foo": {
                            "level": "DEBUG",
                        }
                    },
                    "root": {
                        "level": "INFO",
                        "handlers": ["file"],
                    },
                },
            )

            # Deprovision the tenant
            cleanup_logging_for_tenant("server1")

            # Reprovision the tenant
            configure_logging_for_tenant_with_dict(
                server_name="server1",
                log_config={
                    **base_log_config,
                    "handlers": {
                        "file": {
                            "class": "logging.FileHandler",
                            "formatter": "simple",
                            "filename": log_file2.name,
                        }
                    },
                    "loggers": {
                        "foo": {
                            "level": "DEBUG",
                        }
                    },
                    "root": {
                        "level": "INFO",
                        "handlers": ["file"],
                    },
                },
            )

            with using_server_name("server1"):
                root_logger = logging.getLogger()
                root_logger.error("root error")
                root_logger.warning("root warning")
                root_logger.info("root info")
                root_logger.debug("root debug")

                foo_logger = logging.getLogger("foo")
                foo_logger.error("foo error")
                foo_logger.warning("foo warning")
                foo_logger.info("foo info")
                foo_logger.debug("foo debug")

                bar_logger = logging.getLogger("bar")
                bar_logger.error("bar error")
                bar_logger.warning("bar warning")
                bar_logger.info("bar info")
                bar_logger.debug("bar debug")

            # We shouldn't see any logs in `log_file1` because we depovisioned the
            # tenant with that logging configuration before logging anything.
            #
            # And when we reprovisioned the tenant, we used a different log file
            # (`log_file2`)
            log_file1.flush()
            log_file1.seek(0)
            lines = [
                line.decode("utf-8").strip(" \t\n\r") for line in log_file1.readlines()
            ]
            self.assertEqual(
                lines,
                [],
            )

            # server1 is configured for INFO (and DEBUG for `foo`)
            log_file2.flush()
            log_file2.seek(0)
            lines = [
                line.decode("utf-8").strip(" \t\n\r") for line in log_file2.readlines()
            ]
            self.assertEqual(
                lines,
                [
                    "root error",
                    "root warning",
                    "root info",
                    # "root debug",
                    "foo error",
                    "foo warning",
                    "foo info",
                    "foo debug",
                    "bar error",
                    "bar warning",
                    "bar info",
                    # "bar debug",
                ],
            )


def main():
    unittest.main()


if __name__ == "__main__":
    main()
