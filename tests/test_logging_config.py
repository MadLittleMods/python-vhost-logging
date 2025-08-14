import unittest

from shard.logging_config import namespace_logging_dict_config


class NamespaceLoggingDictConfigCase(unittest.TestCase):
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


def main():
    unittest.main()


if __name__ == "__main__":
    main()
