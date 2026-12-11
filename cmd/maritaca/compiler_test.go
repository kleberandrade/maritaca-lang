package main

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

var compiler string

func TestMain(m *testing.M) {
	dir, err := os.MkdirTemp("", "maritaca-test-")
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	compiler = filepath.Join(dir, "maritaca"+exeSuffix())
	build := exec.Command("go", "build", "-o", compiler, ".")
	build.Stdout, build.Stderr = os.Stdout, os.Stderr
	if err = build.Run(); err != nil {
		os.RemoveAll(dir)
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	code := m.Run()
	os.RemoveAll(dir)
	os.Exit(code)
}

func command(t *testing.T, dir string, args ...string) string {
	t.Helper()
	c := exec.Command(compiler, args...)
	c.Dir = dir
	out, err := c.CombinedOutput()
	if err != nil {
		t.Fatalf("maritaca %v: %v\n%s", args, err, out)
	}
	return string(out)
}
func sourceFile(t *testing.T, dir, name, source string) string {
	t.Helper()
	path := filepath.Join(dir, name)
	if err := os.WriteFile(path, []byte(source), 0600); err != nil {
		t.Fatal(err)
	}
	return path
}
func fixture(t *testing.T, parts ...string) string {
	t.Helper()
	parts = append([]string{"..", "..", "examples"}, parts...)
	path, err := filepath.Abs(filepath.Join(parts...))
	if err != nil {
		t.Fatal(err)
	}
	return path
}
func runProgram(t *testing.T, program string, args ...string) (string, error) {
	t.Helper()
	c := exec.Command(program, args...)
	c.Dir = filepath.Dir(program)
	out, err := c.CombinedOutput()
	return string(out), err
}
func requireError(t *testing.T, want string, c *exec.Cmd) string {
	t.Helper()
	out, err := c.CombinedOutput()
	if err == nil || !strings.Contains(string(out), want) {
		t.Fatalf("expected error containing %q; got %v\n%s", want, err, out)
	}
	return string(out)
}

func TestStandaloneProgram(t *testing.T) {
	dir := t.TempDir()
	cases := []struct {
		name string
		path []string
		want string
	}{
		{"single", []string{"calls.mari"}, "Heard: Café\nBack to the perch!\n...\n"},
		{"modular", []string{"modular", "main.mari"}, "Heard: Café\nBack to the perch!\n...\n"},
	}
	for _, tt := range cases {
		t.Run(tt.name, func(t *testing.T) {
			binary := filepath.Join(dir, tt.name+exeSuffix())
			command(t, dir, "compile", fixture(t, tt.path...), "--output", binary)
			out, err := runProgram(t, binary, "Café", "alarm", "silence")
			if err != nil || out != tt.want {
				t.Fatalf("%v: %q", err, out)
			}
		})
	}
	files, err := os.ReadDir(dir)
	if err != nil || len(files) != 2 {
		t.Fatalf("expected two standalone executables, got %v: %v", files, err)
	}
}

func TestSelfContainedC(t *testing.T) {
	dir := t.TempDir()
	file := sourceFile(t, dir, "main.mari", `tipo Mensagem = Dado(texto: Texto)
fun prefixa(prefixo: Texto) -> Funcao<Mensagem, Texto> =
  fun(item) -> escolha item
    Dado(texto) -> prefixo ++ texto
[Dado("arara"), Dado("maritaca")] |> mapa(prefixa("á\u0000")) |> junta(",") |> Terminal.escreva
`)
	code, binary := filepath.Join(dir, "program.c"), filepath.Join(dir, "program"+exeSuffix())
	emit := exec.Command(compiler, "compile", file, "--emit-c", "-o", code)
	emit.Env = append(os.Environ(), "CC=compiler-that-does-not-exist")
	if out, err := emit.CombinedOutput(); err != nil {
		t.Fatalf("%v\n%s", err, out)
	}
	cc, err := ccCommand()
	if err != nil {
		t.Fatal(err)
	}
	args := append(cc[1:], "-std=c11", "-pedantic-errors", code, "-o", binary)
	if out, err := exec.Command(cc[0], args...).CombinedOutput(); err != nil {
		t.Fatalf("%v\n%s", err, out)
	}
	out, err := runProgram(t, binary)
	if err != nil || out != "á\x00arara,á\x00maritaca\n" {
		t.Fatalf("%v: %q", err, out)
	}
}

func TestEnglishStandardLibrary(t *testing.T) {
	dir := t.TempDir()
	file := sourceFile(t, dir, "main.mari", `fn keep(value: Integer) -> Bool =
  if value >= 2 then true else false

fn report(total: Integer) -> Action<Unit> =
  if total == 5 then Terminal.writeLine("ok") else Terminal.writeLine("wrong")

[1, 2, 3]
  |> filter(keep)
  |> fold(0, fn(sum, item) -> sum + item)
  |> Action.pure
  |> Action.andThen(report)
`)
	if out := command(t, dir, "run", file); out != "ok\n" {
		t.Fatal(out)
	}
}

func TestModuleDiagnostics(t *testing.T) {
	dir := t.TempDir()
	module := sourceFile(t, dir, "dep.mari", "module dep\nfun value() -> Texto = \"private\"\n")
	for _, test := range []struct{ code, want string }{
		{"import dep\ndep.value()\n", "'dep.value' is private"},
		{"import missing\n", "Cannot load module 'missing'"},
	} {
		file := sourceFile(t, dir, "main.mari", test.code)
		requireError(t, test.want, exec.Command(compiler, "check", file))
	}
	file := sourceFile(t, dir, "main.mari", "module main\nimport dep\n")
	sourceFile(t, dir, "dep.mari", "module dep\nexport fun value() -> Texto = 42\n")
	output := requireError(t, "Expected Text, found Integer.", exec.Command(compiler, "check", file))
	if !strings.Contains(output, filepath.Base(module)+":2:") {
		t.Fatal(output)
	}
	sourceFile(t, dir, "dep.mari", "module dep\nimport main\n")
	requireError(t, "Import cycle: main -> dep -> main", exec.Command(compiler, "check", file))
}

func TestModuleIsolationAndRun(t *testing.T) {
	dir := t.TempDir()
	for name, value := range map[string]string{"first": "one", "second": "two"} {
		sourceFile(t, dir, name+".mari", fmt.Sprintf(`module %s
tipo Dado = Dado(texto: Texto)
fun valor() -> Dado = Dado("%s")
export fun mensagem() -> Texto =
  escolha valor()
    Dado(texto) -> texto
`, name, value))
	}
	file := sourceFile(t, dir, "main.mari",
		"import first\nimport second\nTerminal.escreva(first.mensagem() ++ second.mensagem())\n")
	if out := command(t, dir, "run", file); out != "onetwo\n" {
		t.Fatal(out)
	}
}

func TestIntegerOverflow(t *testing.T) {
	file := sourceFile(t, t.TempDir(), "main.mari", "(-9223372036854775808) * -1\n")
	requireError(t, "Result exceeds the Integer range", exec.Command(compiler, "run", file))
}

func TestExhaustivenessPreservesOutput(t *testing.T) {
	dir := t.TempDir()
	file := sourceFile(t, dir, "main.mari", `tipo Sinal = Alarme | Silencio
fun descreve(sinal: Sinal) -> Texto =
  escolha sinal
    Alarme -> "Alarme"
`)
	binary := sourceFile(t, dir, "program"+exeSuffix(), "previous output")
	requireError(t, "Missing patterns: Silencio", exec.Command(compiler, "compile", file, "-o", binary))
	data, err := os.ReadFile(binary)
	if err != nil || string(data) != "previous output" {
		t.Fatalf("%v: %s", err, data)
	}
}

func TestOutputCannotOverwriteAnImport(t *testing.T) {
	dir := t.TempDir()
	const module = "module dep\n"
	imported := sourceFile(t, dir, "dep.mari", module)
	file := sourceFile(t, dir, "main.mari", "import dep\n")
	requireError(t, "outside the input files", exec.Command(compiler, "compile", file, "--emit-c", "-o", imported))
	data, err := os.ReadFile(imported)
	if err != nil || string(data) != module {
		t.Fatalf("%v: %s", err, data)
	}
}
