import sys

from . import launcher


def main():
    action = sys.argv[1] if len(sys.argv) > 1 else "open"
    if action == "serve":
        from . import main as server
        if "--no-browser" not in sys.argv:
            sys.argv.append("--no-browser")
        server.main()
        return
    launcher.main(action)


if __name__ == "__main__":
    main()
