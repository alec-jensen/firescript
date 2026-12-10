fir module std_types_test

type Pair<T, U> owned {
  first: T
  second: U
}

type CopyablePair<T, U> copyable {
  first: T
  second: U
}

type Option<T> owned {
  value: T?
  value__hasval: bool
}

type CopyableOption<T> copyable {
  value: T?
  value__hasval: bool
}

type Result<T, E> owned {
  value: T?
  value__hasval: bool
  error: E?
  error__hasval: bool
}

type CopyableResult<T, E> copyable {
  value: T?
  value__hasval: bool
  error: E?
  error__hasval: bool
}

function<T> @print(value: &T) -> void {
  L0:
    %0 = loadvar.T value
    %1 = cast.string %0
    local text: string = %1
    %2 = loadvar.string text
    call @stdout(%2 borrow)
    %3 = loadvar.string text
    drop %3
    ret
}

function<T> @println(value: &T) -> void {
  L0:
    %0 = loadvar.T value
    %1 = cast.string %0
    local cast_text: string = %1
    %2 = loadvar.string cast_text
    %3 = strconst "\n"
    %4 = binop "+", %2, %3
    local text: string = %4
    %5 = loadvar.string cast_text
    drop %5
    %6 = loadvar.string text
    call @stdout(%6 borrow)
    %7 = loadvar.string text
    drop %7
    ret
}

function<T, U> @Pair.Pair(first: T, second: U) -> Pair {
  L0:
    %0 = alloc.Pair()
    local this: Pair = %0
    %1 = loadvar.T first
    %2 = copy %1
    %3 = loadvar.Pair this
    storefield %3, "first", %2
    %4 = loadvar.U second
    %5 = copy %4
    %6 = loadvar.Pair this
    storefield %6, "second", %5
    %7 = loadvar.T first
    drop %7
    %8 = loadvar.U second
    drop %8
    %9 = loadvar.Pair this
    ret %9
}

function<T, U> @CopyablePair.CopyablePair(first: T, second: U) -> CopyablePair {
  L0:
    %0 = alloc.CopyablePair()
    local this: CopyablePair = %0
    %1 = loadvar.T first
    %2 = copy %1
    %3 = loadvar.CopyablePair this
    storefield %3, "first", %2
    %4 = loadvar.U second
    %5 = copy %4
    %6 = loadvar.CopyablePair this
    storefield %6, "second", %5
    %7 = loadvar.T first
    drop %7
    %8 = loadvar.U second
    drop %8
    %9 = loadvar.CopyablePair this
    ret %9
}

function<T> @Option.Option(value: T?, value__hasval: bool) -> Option {
  L0:
    %0 = alloc.Option()
    local this: Option = %0
    %1 = loadvar.bool value__hasval
    %2 = loadvar.T? value
    %3 = copy %2
    %4 = loadvar.Option this
    storefield %4, "value", %3
    storefield %4, "value__hasval", %1
    %5 = loadvar.T? value
    drop %5
    %6 = loadvar.Option this
    ret %6
}

function<T> @Option.isSome(this: &Option) -> bool {
  L0:
    %0 = loadvar.Option this
    %1 = loadfield.bool %0, "value__hasval"
    ret %1
}

function<T> @Option.isNone(this: &Option) -> bool {
  L0:
    %0 = loadvar.Option this
    %1 = loadfield.bool %0, "value__hasval"
    %2 = unop "!", %1
    ret %2
}

function<T> @Option.Some(value: T) -> Option<T> {
  L0:
    %0 = loadvar.T value
    %1 = copy %0
    %2 = bconst true
    %3 = call.Option<T> @Option.Option(%1 own, %2 own)
    %4 = loadvar.T value
    drop %4
    ret %3
}

function<T> @Option.None() -> Option<T> {
  L0:
    %0 = nullconst T?
    %1 = bconst false
    %2 = call.Option<T> @Option.Option(%0 own, %1 own)
    ret %2
}

function<T> @Option.unwrapOr(this: &mut Option, default: T) -> T {
  L0:
    %0 = loadvar.Option this
    %1 = loadfield.bool %0, "value__hasval"
    br %1, L2, L1

  L1:
    %2 = loadvar.T default
    ret %2

  L2:
    %3 = loadvar.Option this
    %4 = loadfield.T? %3, "value"
    %5 = copy %4
    local v: T = %5
    %6 = loadvar.Option this
    %7 = loadfield.T? %6, "value"
    drop %7
    %8 = bconst false
    %9 = nullconst T?
    %10 = loadvar.Option this
    storefield %10, "value", %9
    storefield %10, "value__hasval", %8
    %11 = loadvar.T default
    drop %11
    %12 = loadvar.T v
    ret %12
}

function<T> @CopyableOption.CopyableOption(value: T?, value__hasval: bool) -> CopyableOption {
  L0:
    %0 = alloc.CopyableOption()
    local this: CopyableOption = %0
    %1 = loadvar.bool value__hasval
    %2 = loadvar.T? value
    %3 = copy %2
    %4 = loadvar.CopyableOption this
    storefield %4, "value", %3
    storefield %4, "value__hasval", %1
    %5 = loadvar.T? value
    drop %5
    %6 = loadvar.CopyableOption this
    ret %6
}

function<T> @CopyableOption.isSome(this: &CopyableOption) -> bool {
  L0:
    %0 = loadvar.CopyableOption this
    %1 = loadfield.bool %0, "value__hasval"
    ret %1
}

function<T> @CopyableOption.isNone(this: &CopyableOption) -> bool {
  L0:
    %0 = loadvar.CopyableOption this
    %1 = loadfield.bool %0, "value__hasval"
    %2 = unop "!", %1
    ret %2
}

function<T> @CopyableOption.Some(value: T) -> CopyableOption<T> {
  L0:
    %0 = loadvar.T value
    %1 = copy %0
    %2 = bconst true
    %3 = call.CopyableOption<T> @CopyableOption.CopyableOption(%1 own, %2 own)
    %4 = loadvar.T value
    drop %4
    ret %3
}

function<T> @CopyableOption.None() -> CopyableOption<T> {
  L0:
    %0 = nullconst T?
    %1 = bconst false
    %2 = call.CopyableOption<T> @CopyableOption.CopyableOption(%0 own, %1 own)
    ret %2
}

function<T> @CopyableOption.unwrapOr(this: &CopyableOption, default: T) -> T {
  L0:
    %0 = loadvar.CopyableOption this
    %1 = loadfield.bool %0, "value__hasval"
    br %1, L2, L1

  L1:
    %2 = loadvar.T default
    ret %2

  L2:
    %3 = loadvar.CopyableOption this
    %4 = loadfield.T? %3, "value"
    %5 = copy %4
    local v: T = %5
    %6 = loadvar.T default
    drop %6
    %7 = loadvar.T v
    ret %7
}

function<T, E> @Result.Result(value: T?, error: E?, value__hasval: bool, error__hasval: bool) -> Result {
  L0:
    %0 = alloc.Result()
    local this: Result = %0
    %1 = loadvar.bool value__hasval
    %2 = loadvar.T? value
    %3 = copy %2
    %4 = loadvar.Result this
    storefield %4, "value", %3
    storefield %4, "value__hasval", %1
    %5 = loadvar.bool error__hasval
    %6 = loadvar.E? error
    %7 = copy %6
    %8 = loadvar.Result this
    storefield %8, "error", %7
    storefield %8, "error__hasval", %5
    %9 = loadvar.T? value
    drop %9
    %10 = loadvar.E? error
    drop %10
    %11 = loadvar.Result this
    ret %11
}

function<T, E> @Result.isOk(this: &Result) -> bool {
  L0:
    %0 = loadvar.Result this
    %1 = loadfield.bool %0, "value__hasval"
    ret %1
}

function<T, E> @Result.isErr(this: &Result) -> bool {
  L0:
    %0 = loadvar.Result this
    %1 = loadfield.bool %0, "error__hasval"
    ret %1
}

function<T, E> @Result.Ok(value: T) -> Result<T, E> {
  L0:
    %0 = loadvar.T value
    %1 = copy %0
    %2 = nullconst E?
    %3 = bconst true
    %4 = bconst false
    %5 = call.Result<T, E> @Result.Result(%1 own, %2 own, %3 own, %4 own)
    %6 = loadvar.T value
    drop %6
    ret %5
}

function<T, E> @Result.Err(error: E) -> Result<T, E> {
  L0:
    %0 = nullconst T?
    %1 = loadvar.E error
    %2 = copy %1
    %3 = bconst false
    %4 = bconst true
    %5 = call.Result<T, E> @Result.Result(%0 own, %2 own, %3 own, %4 own)
    %6 = loadvar.E error
    drop %6
    ret %5
}

function<T, E> @Result.unwrapOr(this: &mut Result, default: T) -> T {
  L0:
    %0 = loadvar.Result this
    %1 = loadfield.bool %0, "value__hasval"
    br %1, L2, L1

  L1:
    %2 = loadvar.T default
    ret %2

  L2:
    %3 = loadvar.Result this
    %4 = loadfield.T? %3, "value"
    %5 = copy %4
    local v: T = %5
    %6 = loadvar.Result this
    %7 = loadfield.T? %6, "value"
    drop %7
    %8 = bconst false
    %9 = nullconst T?
    %10 = loadvar.Result this
    storefield %10, "value", %9
    storefield %10, "value__hasval", %8
    %11 = loadvar.T default
    drop %11
    %12 = loadvar.T v
    ret %12
}

function<T, E> @CopyableResult.CopyableResult(value: T?, error: E?, value__hasval: bool, error__hasval: bool) -> CopyableResult {
  L0:
    %0 = alloc.CopyableResult()
    local this: CopyableResult = %0
    %1 = loadvar.bool value__hasval
    %2 = loadvar.T? value
    %3 = copy %2
    %4 = loadvar.CopyableResult this
    storefield %4, "value", %3
    storefield %4, "value__hasval", %1
    %5 = loadvar.bool error__hasval
    %6 = loadvar.E? error
    %7 = copy %6
    %8 = loadvar.CopyableResult this
    storefield %8, "error", %7
    storefield %8, "error__hasval", %5
    %9 = loadvar.T? value
    drop %9
    %10 = loadvar.E? error
    drop %10
    %11 = loadvar.CopyableResult this
    ret %11
}

function<T, E> @CopyableResult.isOk(this: &CopyableResult) -> bool {
  L0:
    %0 = loadvar.CopyableResult this
    %1 = loadfield.bool %0, "value__hasval"
    ret %1
}

function<T, E> @CopyableResult.isErr(this: &CopyableResult) -> bool {
  L0:
    %0 = loadvar.CopyableResult this
    %1 = loadfield.bool %0, "error__hasval"
    ret %1
}

function<T, E> @CopyableResult.Ok(value: T) -> CopyableResult<T, E> {
  L0:
    %0 = loadvar.T value
    %1 = copy %0
    %2 = nullconst E?
    %3 = bconst true
    %4 = bconst false
    %5 = call.CopyableResult<T, E> @CopyableResult.CopyableResult(%1 own, %2 own, %3 own, %4 own)
    %6 = loadvar.T value
    drop %6
    ret %5
}

function<T, E> @CopyableResult.Err(error: E) -> CopyableResult<T, E> {
  L0:
    %0 = nullconst T?
    %1 = loadvar.E error
    %2 = copy %1
    %3 = bconst false
    %4 = bconst true
    %5 = call.CopyableResult<T, E> @CopyableResult.CopyableResult(%0 own, %2 own, %3 own, %4 own)
    %6 = loadvar.E error
    drop %6
    ret %5
}

function<T, E> @CopyableResult.unwrapOr(this: &CopyableResult, default: T) -> T {
  L0:
    %0 = loadvar.CopyableResult this
    %1 = loadfield.bool %0, "value__hasval"
    br %1, L2, L1

  L1:
    %2 = loadvar.T default
    ret %2

  L2:
    %3 = loadvar.CopyableResult this
    %4 = loadfield.T? %3, "value"
    %5 = copy %4
    local v: T = %5
    %6 = loadvar.T default
    drop %6
    %7 = loadvar.T v
    ret %7
}

function @main() -> void {
  L0:
    %0 = const.int32 42
    %1 = strconst "hello"
    %2 = call.Pair<int32, string> @Pair.Pair(%0 own, %1 own)
    local t1: Pair<int32, string> = %2
    %3 = loadvar.Pair<int32, string> t1
    %4 = loadfield.int32 %3, "first"
    call @println(%4 borrow)
    %5 = loadvar.Pair<int32, string> t1
    %6 = loadfield.string %5, "second"
    call @println(%6 borrow)
    %7 = loadvar.Pair<int32, string> t1
    drop %7
    ret
}
