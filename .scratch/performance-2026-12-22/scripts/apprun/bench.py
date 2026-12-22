# ruff: noqa
"""Entry point; guarded because the app's spawn workers re-import __main__. See bench_main.py."""

if __name__ == "__main__":
    import bench_main  # noqa: F401
