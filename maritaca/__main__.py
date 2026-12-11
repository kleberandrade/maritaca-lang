import argparse
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from .compilador import FalhaDeCompilacao, compile_programa
from .modulos import Projeto
from .sintaxe import ErroMaritaca
from .tipos import Verificador


EXECUTABLE_SUFFIX = ".exe" if os.name == "nt" else ""


def main():
    cli = argparse.ArgumentParser(prog="maritaca", description="Compiler for the Maritaca programming language.")
    comandos = cli.add_subparsers(dest="command", required=True)

    verificar = comandos.add_parser("check", help="Type-check the project and print the type of its entry expression.")
    verificar.add_argument("file", type=Path)

    compilar = comandos.add_parser("compile", help="Build a native executable or emit C11 source.")
    compilar.add_argument("file", type=Path)
    compilar.add_argument("-o", "--output", type=Path, help="Output path.")
    compilar.add_argument("--emit-c", action="store_true", help="Emit self-contained C11 source.")

    executar = comandos.add_parser("run", help="Compile and run the program in a temporary directory.")
    executar.add_argument("file", type=Path)
    executar.add_argument("args", nargs=argparse.REMAINDER, help="Arguments passed to the executable.")
    opcoes = cli.parse_args()
    projeto = Projeto(opcoes.file)
    try:
        programa = projeto.programa()
        tipo = Verificador().programa(programa)
        if opcoes.command == "check":
            print(f"{opcoes.file}: {tipo}")
        elif opcoes.command == "compile":
            sufixo = ".c" if opcoes.emit_c else EXECUTABLE_SUFFIX
            destino = opcoes.output or opcoes.file.with_suffix(sufixo)
            if not opcoes.emit_c and EXECUTABLE_SUFFIX and destino.suffix.lower() != EXECUTABLE_SUFFIX:
                destino = destino.with_name(destino.name + EXECUTABLE_SUFFIX)
            if destino.resolve() in projeto.fontes:
                raise FalhaDeCompilacao("Use --output to choose a path outside the input files.")
            compile_programa(programa, destino, opcoes.emit_c)
        else:
            with TemporaryDirectory(prefix="maritaca-") as temp:
                executavel = Path(temp, "programa" + EXECUTABLE_SUFFIX)
                compile_programa(programa, executavel)
                codigo = subprocess.run([str(executavel), *opcoes.args]).returncode
                return 128 - codigo if codigo < 0 else codigo
    except ErroMaritaca as erro:
        ponto = erro.token
        arquivo = ponto.arquivo or opcoes.file
        print(f"{arquivo}:{ponto.linha}:{ponto.coluna}: {erro}", file=sys.stderr)
        linhas = projeto.fontes.get(ponto.arquivo, "").split("\n")
        if ponto.linha <= len(linhas):
            linha = linhas[ponto.linha - 1]
            print(linha, " " * (ponto.coluna - 1) + "^", sep="\n", file=sys.stderr)
        return 1
    except (OSError, FalhaDeCompilacao, UnicodeError) as erro:
        print(f"{opcoes.file}: {erro}", file=sys.stderr)
        return 1
    except RecursionError:
        print(f"{opcoes.file}: Project exceeds the compiler nesting limit.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
