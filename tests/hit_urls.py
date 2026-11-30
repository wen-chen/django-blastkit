"""hit_url callables used by the tests."""


def detail(hit, database):
    words = hit.title.split()
    return f"/detail/{words[1]}/" if len(words) > 1 else None


def broken(hit, database):
    raise RuntimeError("boom")


def javascript(hit, database):
    return "javascript:alert(1)"
