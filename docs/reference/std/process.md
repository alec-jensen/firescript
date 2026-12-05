# Process (`std.process`)

[IMPLEMENTED]

The `std.process` module controls the running program as a whole.

## `exit(status: int32)`

```firescript
fn exit(status: int32) -> void
```

Ends the program immediately with exit status `status`. It never returns: the statements after the
call do not run, from any depth of nested calls or loops.

Like a [runtime trap](../error_handling.md), `exit` does not unwind. No destructors run and
nothing is dropped. Output already written with `print`/`println` is not lost.

On Windows the status is the process's 32-bit exit code; a negative `status` is reported as its
two's-complement value (`exit(-1)` exits with `0xFFFFFFFF`). Shells and other platforms may show
only the low 8 bits.

**Example:**

```firescript
import @firescript/std.io.println;
import @firescript/std.process.exit;

fn findAnswer() -> int32 {
    println("found it");
    exit(0);
    return 0;
}

println(findAnswer() as string);
```

`exit` returns `void`, so a function whose last statement is `exit(...)` still needs a `return`
on that path to satisfy the missing-return check.
