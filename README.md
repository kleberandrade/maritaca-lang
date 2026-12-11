# Maritaca

Maritaca is a statically typed functional programming language with Portuguese core syntax and an English compiler interface. It compiles a project of one or more `.mari` files into one native executable through C11. The executable runs without Python on the platform it was built for.

## Install and build

You need Python 3.10 or newer and a C11 toolchain. On macOS and Linux, the compiler uses `cc` by default. On Windows it uses `clang` with the Visual Studio C++ build tools and Windows SDK. Set `CC` to select a different compiler. For MinGW GCC, use `CC="gcc -municode"` for the Unicode entry point.

```sh
python -m pip install .
maritaca check exemplos/modular/main.mari
maritaca compile exemplos/modular/main.mari --output flock
./flock "Found it" alarme silencio
```

The last command is `.\flock.exe "Found it" alarme silencio` in PowerShell. Maritaca adds the `.exe` suffix on Windows.

```text
Heard: Found it
Back to the perch!
...
```

From a source checkout, you can also use `python -m maritaca` in place of the installed `maritaca` command. The CLI supports three commands:

| Command | Result |
| --- | --- |
| `maritaca check FILE` | Type-check the entry file and its imports. |
| `maritaca compile FILE -o OUTPUT` | Produce one native executable. With `--emit-c`, write a self-contained C11 file. |
| `maritaca run FILE ARGS...` | Compile and run the program in a temporary directory. |

## Organize a project

Imports are relative to the directory of the entry file. For example, `import bando.sinais` loads `bando/sinais.mari` and requires that file to declare `module bando.sinais`. Module names use lowercase ASCII letters, digits, and underscores, and each component starts with a letter.

```text
main.mari
bando/
  sinais.mari
  respostas.mari
```

In `bando/sinais.mari`:

```text
module bando.sinais

export tipo Sinal = Contato(texto: Texto) | Alarme

export fun reconhece(palavra: Texto) -> Sinal =
  se palavra == "alarme" entao Alarme senao Contato(palavra)
```

In `main.mari`:

```text
import bando.sinais as Sinais

fun descreve(sinal: Sinais.Sinal) -> Texto =
  escolha sinal
    Sinais.Contato(texto) -> "Heard: " ++ texto
    Sinais.Alarme        -> "Back to the perch!"

Sinais.reconhece("alarme") |> descreve |> Terminal.escreva
```

- Imports come before declarations. `as` changes the import qualifier. Without it, use the last component of the module name, such as `sinais.reconhece`.
- Declarations are private by default. `export` exposes a function or type. Exporting a type also exposes its constructors.
- Modules can import other modules. The compiler includes each dependency once and reports import cycles. Only the entry file may contain a top-level expression, and its `module` declaration is optional.

## Language essentials

Values and lists are immutable. Core types include signed 64-bit `Inteiro`, `Texto`, and `Logico`, with `Lista<T>` for lists and `Funcao<Arg, Return>` for a unary function. Named functions declare their parameter and return types. Anonymous functions such as `fun(x) -> x * 2` infer their types and can capture local values.

`value |> f(other)` means `f(value, other)`. The standard library includes `mapa` (map), `filtra` (filter), `dobra` (fold), and `junta` (join). Use `tipo` to define variants and `escolha` to match them exhaustively.

`Acao<T>` describes an effect that yields a `T`. The executable runs the action returned by the entry expression. `Terminal.argumentos()` reads the process arguments, `Terminal.escreva(text)` writes a line, and `Acao.encadeia(action, f)` passes the result of an action to the next one. `Acao.valor(value)` yields a value immediately.

Recursion uses the native stack. Allocated values are reclaimed at process exit.

## Test

```sh
python -m unittest discover -s testes -v
```

GitHub Actions runs the test suite on Linux, macOS, and Windows. The tests build and execute native programs, including a project with transitive imports.
