import logging


class Colors:
    """ANSI color codes"""

    BLACK = "\033[0;30m"
    RED = "\033[0;31m"
    GREEN = "\033[0;32m"
    BROWN = "\033[0;33m"
    BLUE = "\033[0;34m"
    PURPLE = "\033[0;35m"
    CYAN = "\033[0;36m"
    LIGHT_GRAY = "\033[0;37m"
    DARK_GRAY = "\033[1;30m"
    LIGHT_RED = "\033[1;31m"
    LIGHT_GREEN = "\033[1;32m"
    YELLOW = "\033[1;33m"
    LIGHT_BLUE = "\033[1;34m"
    LIGHT_PURPLE = "\033[1;35m"
    LIGHT_CYAN = "\033[1;36m"
    LIGHT_WHITE = "\033[1;37m"
    BOLD = "\033[1m"
    FAINT = "\033[2m"
    ITALIC = "\033[3m"
    UNDERLINE = "\033[4m"
    BLINK = "\033[5m"
    NEGATIVE = "\033[7m"
    CROSSED = "\033[9m"
    END = "\033[0m"
    # cancel SGR codes if we don't write to a terminal
    if not __import__("sys").stdout.isatty():
        for _ in dir():
            if isinstance(_, str) and _[0] != "_":
                locals()[_] = ""
    else:
        # set Windows console in VT mode
        # (skipped when the console already processes VT sequences, as modern
        # terminals do: loading ctypes just to set a flag that is already
        # set costs several milliseconds of every start-up)
        if __import__("sys").platform == "win32" and not getattr(
            __import__("sys").modules.get("nt"), "_supports_virtual_terminal", lambda: False
        )():
            kernel32 = __import__("ctypes").windll.kernel32
            kernel32.SetConsoleMode(kernel32.GetStdHandle(-11), 7)
            del kernel32


class LogFormatter(logging.Formatter):
    prefix = f"{Colors.BLUE}[%(asctime)s] "
    msg = "[%(levelname)8s] --- %(message)s "
    suffix = f"{Colors.DARK_GRAY}"

    FORMATS = {
        logging.DEBUG: prefix
        + Colors.LIGHT_GRAY
        + msg
        + suffix
        + "(%(name)s - %(filename)s:%(lineno)s)"
        + Colors.END,
        logging.INFO: prefix + Colors.LIGHT_WHITE + msg + suffix + Colors.END,
        logging.WARNING: prefix + Colors.YELLOW + msg + suffix + Colors.END,
        logging.ERROR: prefix + Colors.LIGHT_RED + msg + suffix + Colors.END,
        logging.CRITICAL: prefix + Colors.LIGHT_PURPLE + msg + suffix + Colors.END,
    }

    def format(self, record):
        log_fmt = self.FORMATS.get(record.levelno)
        formatter = logging.Formatter(log_fmt, "%H:%M:%S")
        return formatter.format(record)


class JsonFormatter(logging.Formatter):
    def format(self, record):
        import json
        
        # Determine if the message is a CompileTimeError instance
        # Try to import here to avoid circular imports if needed
        try:
            from errors import CompileTimeError
            is_compile_error = isinstance(record.msg, CompileTimeError)
            compile_err = record.msg if is_compile_error else None
        except ImportError:
            is_compile_error = False
            compile_err = None

        if is_compile_error and compile_err is not None:
            # Output full structured data
            event = {
                "type": "diagnostic",
                "level": record.levelname.lower(),
                "code": compile_err.code,
                "category": compile_err.category.value,
                "message": compile_err.message,
                "file": compile_err.source_file,
                "line": compile_err.line,
                "column": compile_err.column,
                "snippet": compile_err.snippet,
            }
        else:
            # Plain log event
            event = {
                "type": "log",
                "level": record.levelname.lower(),
                "message": record.getMessage()
            }
            
        return json.dumps(event)
