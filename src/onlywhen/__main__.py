"""Allow ``python -m onlywhen`` invocation."""

import sys

from tomcat.cli import main

if __name__ == "__main__":
    sys.exit(main())
