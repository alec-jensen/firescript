fir module nullable_advanced

type Config owned {
  host: string
  port: string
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

function @Config.Config(host: string, port: string) -> Config {
  L0:
    %0 = alloc.Config()
    local this: Config = %0
    %1 = loadvar.string host
    %2 = copy %1
    %3 = loadvar.Config this
    storefield %3, "host", %2
    %4 = loadvar.string port
    %5 = copy %4
    %6 = loadvar.Config this
    storefield %6, "port", %5
    %7 = loadvar.string port
    drop %7
    %8 = loadvar.string host
    drop %8
    %9 = loadvar.Config this
    ret %9
}

function @Config.address(this: &Config) -> string {
  L0:
    %0 = loadvar.Config this
    %1 = loadfield.string %0, "port"
    %2 = nullconst string?
    %3 = binop "!=", %1, %2
    br %3, L2, L1

  L1:
    %4 = loadvar.Config this
    %5 = loadfield.string %4, "host"
    %6 = copy %5
    ret %6

  L2:
    %7 = loadvar.Config this
    %8 = loadfield.string %7, "host"
    %9 = strconst ":"
    %10 = binop "+", %8, %9
    %11 = loadvar.Config this
    %12 = loadfield.string %11, "port"
    %13 = binop "+", %10, %12
    ret %13
}

function @main() -> void {
  L0:
    %0 = strconst "localhost"
    %1 = strconst "8080"
    %2 = call.Config @Config.Config(%0 own, %1 own)
    local c1: Config = %2
    %3 = strconst "example.com"
    %4 = strconst "1111"
    %5 = call.Config @Config.Config(%3 own, %4 own)
    local c2: Config = %5
    %6 = loadvar.Config c1
    %7 = mcall.string %6, "address"()
    call @println(%7 borrow)
    %8 = loadvar.Config c2
    %9 = mcall.string %8, "address"()
    call @println(%9 borrow)
    %10 = strconst "first"
    local a: string? = %10
    %11 = nullconst string?
    local b: string? = %11
    %12 = strconst "third"
    local c: string? = %12
    %13 = const.int32 0
    local count: int32 = %13
    %14 = loadvar.string? a
    %15 = nullconst string?
    %16 = binop "!=", %14, %15
    br %16, L2, L1

  L1:
    %17 = loadvar.string? b
    %18 = nullconst string?
    %19 = binop "!=", %17, %18
    br %19, L4, L3

  L2:
    %20 = loadvar.int32 count
    %21 = const.int32 1
    %22 = binop "+", %20, %21
    storevar count, %22
    jmp L1

  L3:
    %23 = loadvar.string? c
    %24 = nullconst string?
    %25 = binop "!=", %23, %24
    br %25, L6, L5

  L4:
    %26 = loadvar.int32 count
    %27 = const.int32 1
    %28 = binop "+", %26, %27
    storevar count, %28
    jmp L3

  L5:
    %29 = loadvar.int32 count
    call @println(%29 borrow)
    %30 = nullconst string?
    local val: string? = %30
    %31 = loadvar.string? val
    %32 = nullconst string?
    %33 = binop "==", %31, %32
    call @println(%33 borrow)
    %34 = strconst "assigned"
    %35 = loadvar.string? val
    drop %35
    storevar val, %34
    %36 = loadvar.string? val
    %37 = nullconst string?
    %38 = binop "!=", %36, %37
    call @println(%38 borrow)
    %39 = loadvar.string? val
    drop %39
    %40 = loadvar.string? c
    drop %40
    %41 = loadvar.string? b
    drop %41
    %42 = loadvar.string? a
    drop %42
    %43 = loadvar.Config c2
    drop %43
    %44 = loadvar.Config c1
    drop %44
    ret

  L6:
    %45 = loadvar.int32 count
    %46 = const.int32 1
    %47 = binop "+", %45, %46
    storevar count, %47
    jmp L5
}
