import importlib.util


def _load():
    spec = importlib.util.spec_from_file_location("greet", "/app/greet.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_greet_name():
    assert _load().greet("Ada") == "Hello, Ada!"


def test_greet_empty():
    assert _load().greet("") == "Hello, world!"
