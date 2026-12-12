# Tests

Run `python3 -m unittest discover -v` from the project directory. The suite opens temporary stores and does not require the deployed API.

Where pytest is already available, `pytest -q` may run the same unittest-compatible suite. Deployment and the standard-library test runner require no package installation. Use `python3 -m app demo` to replay the domain example as a JSON document.

The Shiwan loading narrative has a dedicated acceptance suite and one-command replay:

```sh
pytest -q tests/test_loading_dispatch.py
python3 -m app loading-scenario
```

The scenario report checks the initial two-stool assignment, Qing's late leave, idempotent retry, both-workers-absent branch, and 30 rounds of ten-workstation inspection with at least 29 rounds under 25 ms.
