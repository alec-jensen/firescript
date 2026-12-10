fir module inheritance

type Person owned {
  name: string
  age: int32
}

type Student owned : Person {
  name: string
  age: int32
  school: string
}

type A owned {
  id: string
}

type B owned : A {
  id: string
  bid: string
}

type C owned : B {
  bid: string
  id: string
  cid: string
}

type D owned : C {
  cid: string
  bid: string
  id: string
  did: string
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

function @Person.Person(name: string, age: int32) -> Person {
  L0:
    %0 = alloc.Person()
    local this: Person = %0
    %1 = loadvar.string name
    %2 = copy %1
    %3 = loadvar.Person this
    storefield %3, "name", %2
    %4 = loadvar.int32 age
    %5 = loadvar.Person this
    storefield %5, "age", %4
    %6 = loadvar.string name
    drop %6
    %7 = loadvar.Person this
    ret %7
}

function @Person.describe(this: &Person) -> string {
  L0:
    %0 = loadvar.Person this
    %1 = loadfield.string %0, "name"
    %2 = strconst " is "
    %3 = binop "+", %1, %2
    %4 = loadvar.Person this
    %5 = loadfield.int32 %4, "age"
    %6 = cast.string %5
    %7 = binop "+", %3, %6
    ret %7
}

function @Student.Student(name: string, age: int32, school: string) -> Student {
  L0:
    %0 = alloc.Student()
    local this: Student = %0
    %1 = loadvar.string name
    %2 = copy %1
    %3 = loadvar.int32 age
    %4 = call.Person @Person.Person(%2 own, %3 own)
    %5 = loadvar.Student this
    %6 = loadfield.string %4, "name"
    storefield %5, "name", %6
    %7 = loadfield.int32 %4, "age"
    storefield %5, "age", %7
    call @free_shallow(%4 own)
    %8 = loadvar.string school
    %9 = copy %8
    %10 = loadvar.Student this
    storefield %10, "school", %9
    %11 = loadvar.string name
    drop %11
    %12 = loadvar.string school
    drop %12
    %13 = loadvar.Student this
    ret %13
}

function @Student.describe(this: &Student) -> string {
  L0:
    %0 = loadvar.Student this
    %1 = loadfield.string %0, "name"
    %2 = strconst " is "
    %3 = binop "+", %1, %2
    %4 = loadvar.Student this
    %5 = loadfield.int32 %4, "age"
    %6 = cast.string %5
    %7 = binop "+", %3, %6
    %8 = strconst " at "
    %9 = binop "+", %7, %8
    %10 = loadvar.Student this
    %11 = loadfield.string %10, "school"
    %12 = binop "+", %9, %11
    ret %12
}

function @A.A(id: string) -> A {
  L0:
    %0 = alloc.A()
    local this: A = %0
    %1 = loadvar.string id
    %2 = copy %1
    %3 = loadvar.A this
    storefield %3, "id", %2
    %4 = loadvar.string id
    drop %4
    %5 = loadvar.A this
    ret %5
}

function @A.root(this: &A) -> string {
  L0:
    %0 = loadvar.A this
    %1 = loadfield.string %0, "id"
    %2 = copy %1
    ret %2
}

function @A.chain(this: &A) -> string {
  L0:
    %0 = strconst "A("
    %1 = loadvar.A this
    %2 = loadfield.string %1, "id"
    %3 = binop "+", %0, %2
    %4 = strconst ")"
    %5 = binop "+", %3, %4
    ret %5
}

function @B.B(id: string, bid: string) -> B {
  L0:
    %0 = alloc.B()
    local this: B = %0
    %1 = loadvar.string id
    %2 = copy %1
    %3 = call.A @A.A(%2 own)
    %4 = loadvar.B this
    %5 = loadfield.string %3, "id"
    storefield %4, "id", %5
    call @free_shallow(%3 own)
    %6 = loadvar.string bid
    %7 = copy %6
    %8 = loadvar.B this
    storefield %8, "bid", %7
    %9 = loadvar.string id
    drop %9
    %10 = loadvar.string bid
    drop %10
    %11 = loadvar.B this
    ret %11
}

function @B.onlyB(this: &B) -> string {
  L0:
    %0 = loadvar.B this
    %1 = loadfield.string %0, "bid"
    %2 = copy %1
    ret %2
}

function @B.chain(this: &B) -> string {
  L0:
    %0 = strconst "A("
    %1 = loadvar.B this
    %2 = loadfield.string %1, "id"
    %3 = binop "+", %0, %2
    %4 = strconst ")->B("
    %5 = binop "+", %3, %4
    %6 = loadvar.B this
    %7 = loadfield.string %6, "bid"
    %8 = binop "+", %5, %7
    %9 = strconst ")"
    %10 = binop "+", %8, %9
    ret %10
}

function @B.root(this: &B) -> string {
  L0:
    %0 = loadvar.B this
    %1 = loadfield.string %0, "id"
    %2 = copy %1
    ret %2
}

function @C.C(id: string, bid: string, cid: string) -> C {
  L0:
    %0 = alloc.C()
    local this: C = %0
    %1 = loadvar.string id
    %2 = copy %1
    %3 = loadvar.string bid
    %4 = copy %3
    %5 = call.B @B.B(%2 own, %4 own)
    %6 = loadvar.C this
    %7 = loadfield.string %5, "id"
    storefield %6, "id", %7
    %8 = loadfield.string %5, "bid"
    storefield %6, "bid", %8
    call @free_shallow(%5 own)
    %9 = loadvar.string cid
    %10 = copy %9
    %11 = loadvar.C this
    storefield %11, "cid", %10
    %12 = loadvar.string id
    drop %12
    %13 = loadvar.string bid
    drop %13
    %14 = loadvar.string cid
    drop %14
    %15 = loadvar.C this
    ret %15
}

function @C.onlyC(this: &C) -> string {
  L0:
    %0 = loadvar.C this
    %1 = loadfield.string %0, "cid"
    %2 = copy %1
    ret %2
}

function @C.chain(this: &C) -> string {
  L0:
    %0 = strconst "A("
    %1 = loadvar.C this
    %2 = loadfield.string %1, "id"
    %3 = binop "+", %0, %2
    %4 = strconst ")->B("
    %5 = binop "+", %3, %4
    %6 = loadvar.C this
    %7 = loadfield.string %6, "bid"
    %8 = binop "+", %5, %7
    %9 = strconst ")->C("
    %10 = binop "+", %8, %9
    %11 = loadvar.C this
    %12 = loadfield.string %11, "cid"
    %13 = binop "+", %10, %12
    %14 = strconst ")"
    %15 = binop "+", %13, %14
    ret %15
}

function @C.onlyB(this: &C) -> string {
  L0:
    %0 = loadvar.C this
    %1 = loadfield.string %0, "bid"
    %2 = copy %1
    ret %2
}

function @C.root(this: &C) -> string {
  L0:
    %0 = loadvar.C this
    %1 = loadfield.string %0, "id"
    %2 = copy %1
    ret %2
}

function @D.D(id: string, bid: string, cid: string, did: string) -> D {
  L0:
    %0 = alloc.D()
    local this: D = %0
    %1 = loadvar.string id
    %2 = copy %1
    %3 = loadvar.string bid
    %4 = copy %3
    %5 = loadvar.string cid
    %6 = copy %5
    %7 = call.C @C.C(%2 own, %4 own, %6 own)
    %8 = loadvar.D this
    %9 = loadfield.string %7, "id"
    storefield %8, "id", %9
    %10 = loadfield.string %7, "bid"
    storefield %8, "bid", %10
    %11 = loadfield.string %7, "cid"
    storefield %8, "cid", %11
    call @free_shallow(%7 own)
    %12 = loadvar.string did
    %13 = copy %12
    %14 = loadvar.D this
    storefield %14, "did", %13
    %15 = loadvar.string id
    drop %15
    %16 = loadvar.string bid
    drop %16
    %17 = loadvar.string cid
    drop %17
    %18 = loadvar.string did
    drop %18
    %19 = loadvar.D this
    ret %19
}

function @D.chain(this: &D) -> string {
  L0:
    %0 = strconst "A("
    %1 = loadvar.D this
    %2 = loadfield.string %1, "id"
    %3 = binop "+", %0, %2
    %4 = strconst ")->B("
    %5 = binop "+", %3, %4
    %6 = loadvar.D this
    %7 = loadfield.string %6, "bid"
    %8 = binop "+", %5, %7
    %9 = strconst ")->C("
    %10 = binop "+", %8, %9
    %11 = loadvar.D this
    %12 = loadfield.string %11, "cid"
    %13 = binop "+", %10, %12
    %14 = strconst ")->D("
    %15 = binop "+", %13, %14
    %16 = loadvar.D this
    %17 = loadfield.string %16, "did"
    %18 = binop "+", %15, %17
    %19 = strconst ")"
    %20 = binop "+", %18, %19
    ret %20
}

function @D.onlyC(this: &D) -> string {
  L0:
    %0 = loadvar.D this
    %1 = loadfield.string %0, "cid"
    %2 = copy %1
    ret %2
}

function @D.onlyB(this: &D) -> string {
  L0:
    %0 = loadvar.D this
    %1 = loadfield.string %0, "bid"
    %2 = copy %1
    ret %2
}

function @D.root(this: &D) -> string {
  L0:
    %0 = loadvar.D this
    %1 = loadfield.string %0, "id"
    %2 = copy %1
    ret %2
}

function @main() -> void {
  L0:
    %0 = strconst "Jane"
    %1 = const.int32 18
    %2 = strconst "School"
    %3 = call.Student @Student.Student(%0 own, %1 own, %2 own)
    local s: Student = %3
    %4 = loadvar.Student s
    %5 = mcall.string %4, "describe"()
    call @println(%5 borrow)
    %6 = loadvar.Student s
    %7 = loadfield.string %6, "name"
    call @println(%7 borrow)
    %8 = loadvar.Student s
    %9 = loadfield.int32 %8, "age"
    call @println(%9 borrow)
    %10 = loadvar.Student s
    drop %10
    %11 = strconst "a"
    %12 = strconst "b"
    %13 = strconst "c"
    %14 = strconst "d"
    %15 = call.D @D.D(%11 own, %12 own, %13 own, %14 own)
    local d: D = %15
    %16 = loadvar.D d
    %17 = mcall.string %16, "chain"()
    call @println(%17 borrow)
    %18 = loadvar.D d
    %19 = loadfield.string %18, "id"
    call @println(%19 borrow)
    %20 = loadvar.D d
    %21 = loadfield.string %20, "bid"
    call @println(%21 borrow)
    %22 = loadvar.D d
    %23 = loadfield.string %22, "cid"
    call @println(%23 borrow)
    %24 = loadvar.D d
    %25 = loadfield.string %24, "did"
    call @println(%25 borrow)
    %26 = loadvar.D d
    %27 = mcall.string %26, "root"()
    call @println(%27 borrow)
    %28 = loadvar.D d
    %29 = mcall.string %28, "onlyB"()
    call @println(%29 borrow)
    %30 = loadvar.D d
    %31 = mcall.string %30, "onlyC"()
    call @println(%31 borrow)
    %32 = loadvar.D d
    drop %32
    ret
}
