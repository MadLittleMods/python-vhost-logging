# Per-tenant logging for vhosting

Proof of concept for per-tenant logging in a virtual hosting environment.

Allows for per-tenant logging configuration.

### Background

The multi-server application example is based off the example in the Python docs. The
base example they give works to separate logs based on the server but does not allow
per-server logging config.

> For the purposes of illustration, say that you have different web applications, each independent of the other but running in the same Python process and using a library common to them. How can each of these applications have their own log, where all logging messages from the library (and other request processing code) are directed to the appropriate application’s log file, while including in the log additional contextual information such as client IP, HTTP request method and client username?
>
> *-- https://docs.python.org/3/howto/logging-cookbook.html#use-of-contextvars*


### Install


```
poetry install
```


### Run

```
poetry run shard
```



### Testing

```
poetry run python tests/test_logging_config.py
```
