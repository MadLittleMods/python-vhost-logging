import unittest

from shard.logging_config import namespace_logging_dict_config


class NamespaceLoggingDictConfigCase(unittest.TestCase):
    """
    Test `namespace_logging_dict_config`
    """

    def test_namespace_formatters(self):
        log_config = {
            "version": 1,
            "formatters": {"simple": "%(message)s"},
        }
        new_log_config = namespace_logging_dict_config(
            namespace="ns", log_config=log_config
        )
        self.assertDictEqual(
            new_log_config["formatters"],
            {"ns.simple": "%(message)s"},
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
            "formatters": {"simple": "%(message)s"},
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


def main():
    unittest.main()


if __name__ == "__main__":
    main()
