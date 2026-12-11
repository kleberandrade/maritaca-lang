# Maritaca

Maritaca is a statically typed functional programming language. Its standalone compiler is written in Go and translates a project of one or more `.mari` files into a single native executable through C11.

## Get the compiler

Download the artifact for your system from a successful [Build and test run](https://github.com/kleberandrade/maritaca-lang/actions/workflows/ci.yml). After extracting it on macOS or Linux, run `chmod +x maritaca` and place it on your PATH. To build Maritaca itself from source with Go 1.25 or later:

```sh
go install ./cmd/maritaca
```

Put Go's binary directory on your PATH. To compile a Maritaca program, you need a C11 toolchain on the build machine. Maritaca uses `cc` by default on macOS and Linux, and `clang` with the Visual Studio C++ tools and Windows SDK on Windows. Override the command with `CC`. For MinGW GCC, set `CC` to `gcc -municode` for the Unicode entry point.

```sh
maritaca check examples/modular/main.mari
maritaca compile examples/modular/main.mari --output flock
./flock "Found it" alarm silence
```

In PowerShell the last command is `.\flock.exe "Found it" alarm silence`. Maritaca adds `.exe` on Windows. The generated executable runs directly on its target without Go, Node.js, or a C toolchain.

```text
Heard: Found it
Back to the perch!
...
```

| Command | Result |
| --- | --- |
| `maritaca check FILE` | Type-check the entry file and its imports. |
| `maritaca compile FILE -o OUTPUT` | Produce one native executable. With `--emit-c`, write a self-contained C11 file. |
| `maritaca run FILE ARGS...` | Compile and run the program in a temporary directory. |

## Organize a project

Imports are relative to the directory of the entry file. For example, `import flock.signals` loads `flock/signals.mari` and requires that file to declare `module flock.signals`. Module names use lowercase ASCII letters, digits, and underscores, and each component starts with a letter.

```text
main.mari
flock/
  signals.mari
  responses.mari
```

In `flock/signals.mari`:

```text
module flock.signals

export type Signal = Contact(message: Text) | Alarm

export fn recognize(word: Text) -> Signal =
  if word == "alarm" then Alarm else Contact(word)
```

In `main.mari`:

```text
import flock.signals as Signals

fn describe(signal: Signals.Signal) -> Text =
  match signal
    Signals.Contact(message) -> "Heard: " ++ message
    Signals.Alarm            -> "Back to the perch!"

Signals.recognize("alarm") |> describe |> Terminal.writeLine
```

- Imports come before declarations. `as` changes the import qualifier. Without it, use the last component of the module name, such as `signals.recognize`.
- Declarations are private by default. `export` exposes a function or type. Exporting a type also exposes its constructors.
- Modules can import other modules. The compiler includes each dependency once and reports import cycles. Only the entry file may contain a top-level expression, and its `module` declaration is optional.

## Language essentials

Values and lists are immutable. Core types include signed 64-bit `Integer`, `Text`, and `Bool`, with `List<T>` for lists and `Function<Arg, Return>` for a unary function. Named functions declare their parameter and return types. Anonymous functions such as `fn(x) -> x * 2` infer their types and can capture local values.

`value |> f(other)` means `f(value, other)`. The standard library includes `map`, `filter`, `fold`, and `join`. Use `type` to define variants and `match` to handle them exhaustively.

`Action<T>` describes an effect that yields a `T`. The executable runs the action returned by the entry expression. `Terminal.arguments()` reads the process arguments, `Terminal.writeLine(text)` writes a line, and `Action.andThen(action, f)` passes the result of an action to the next one. `Action.pure(value)` yields a value immediately.

The original Portuguese keywords, type names, and standard-library functions remain available as aliases.

Recursion uses the native stack. Allocated values are reclaimed at process exit.

## Contribute

Run `go test ./... -v` with a C11 toolchain to test the compiler and generated executables. GitHub Actions runs these tests on Linux, macOS, and Windows and publishes the standalone compiler as a build artifact for each target.

For Git hooks, use Node.js 22.12 or later and run `npm ci`. This installs Husky's `commit-msg` hook. Use [Conventional Commits](https://www.conventionalcommits.org/), such as `feat(compiler): add a new expression` or `fix(modules): report missing aliases`. CI also checks commit messages on branch pushes and pull requests. Node.js is only used for contributor tooling.

## License

Maritaca is released under the [MIT License](LICENSE).
