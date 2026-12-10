fir module strings_concatenation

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

function @main() -> void {
  L0:
    %0 = strconst "Hello"
    local s1: string = %0
    %1 = strconst "World"
    local s2: string = %1
    %2 = loadvar.string s1
    %3 = strconst ", "
    %4 = binop "+", %2, %3
    %5 = loadvar.string s2
    %6 = binop "+", %4, %5
    %7 = strconst "!"
    %8 = binop "+", %6, %7
    local greeting: string = %8
    %9 = loadvar.string greeting
    call @println(%9 borrow)
    %10 = strconst "Line 1"
    %11 = strconst " "
    %12 = binop "+", %10, %11
    %13 = strconst "Line 2"
    %14 = binop "+", %12, %13
    %15 = strconst " "
    %16 = binop "+", %14, %15
    %17 = strconst "Line 3"
    %18 = binop "+", %16, %17
    local multi: string = %18
    %19 = loadvar.string multi
    call @println(%19 borrow)
    %20 = const.int32 5
    local count: int32 = %20
    %21 = strconst "Count: "
    %22 = loadvar.int32 count
    %23 = cast.string %22
    %24 = binop "+", %21, %23
    local result: string = %24
    %25 = loadvar.string result
    call @println(%25 borrow)
    %26 = strconst "Alice"
    local name: string = %26
    %27 = strconst "30"
    local age_str: string = %27
    %28 = strconst "Name: "
    %29 = loadvar.string name
    %30 = binop "+", %28, %29
    %31 = strconst ", Age: "
    %32 = binop "+", %30, %31
    %33 = loadvar.string age_str
    %34 = binop "+", %32, %33
    local info: string = %34
    %35 = loadvar.string info
    call @println(%35 borrow)
    %36 = strconst ""
    local build: string = %36
    %37 = loadvar.string build
    %38 = strconst "a"
    %39 = binop "+", %37, %38
    %40 = loadvar.string build
    drop %40
    storevar build, %39
    %41 = loadvar.string build
    %42 = strconst "b"
    %43 = binop "+", %41, %42
    %44 = loadvar.string build
    drop %44
    storevar build, %43
    %45 = loadvar.string build
    %46 = strconst "c"
    %47 = binop "+", %45, %46
    %48 = loadvar.string build
    drop %48
    storevar build, %47
    %49 = loadvar.string build
    call @println(%49 borrow)
    %50 = loadvar.string build
    drop %50
    %51 = loadvar.string info
    drop %51
    %52 = loadvar.string age_str
    drop %52
    %53 = loadvar.string name
    drop %53
    %54 = loadvar.string result
    drop %54
    %55 = loadvar.string multi
    drop %55
    %56 = loadvar.string greeting
    drop %56
    %57 = loadvar.string s2
    drop %57
    %58 = loadvar.string s1
    drop %58
    ret
}
