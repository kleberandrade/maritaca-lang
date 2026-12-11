from pathlib import Path
import os
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


RAIZ = Path(__file__).resolve().parents[1]


class CompiladorTest(unittest.TestCase):
    def setUp(self):
        temporario = TemporaryDirectory()
        self.addCleanup(temporario.cleanup)
        self.pasta = Path(temporario.name)
        self.fonte = self.pasta / "teste.mari"
        self.binario = self.pasta / ("teste.exe" if os.name == "nt" else "teste")

    def comando(self, *args, env=None):
        return subprocess.run(
            [sys.executable, "-m", "maritaca", *args],
            cwd=RAIZ, env=env, capture_output=True, text=True, timeout=20,
        )

    def roda_binario(self, *args):
        return subprocess.run(
            [self.binario, *args],
            cwd=self.pasta, capture_output=True, timeout=5,
        )

    def test_executavel_fora_do_projeto(self):
        programa = RAIZ / "exemplos" / "chamados.mari"
        compilacao = self.comando("compile", programa, "-o", self.binario)
        self.assertEqual(compilacao.returncode, 0, compilacao.stderr)
        resultado = self.roda_binario("Tem pão", "alarme", "silencio")
        self.assertEqual(resultado.returncode, 0, resultado.stderr)
        self.assertEqual(resultado.stdout.decode(), "Ouvi: Tem pão\nVoltem ao poleiro!\n...\n")

    def test_c_autonomo_com_captura_e_texto_binario(self):
        self.fonte.write_text(
            'tipo Mensagem = Dado(texto: Texto)\n'
            'fun prefixa(prefixo: Texto) -> Funcao<Mensagem, Texto> =\n'
            '  fun(item) -> escolha item\n'
            '    Dado(texto) -> prefixo ++ texto\n'
            '[Dado("arara"), Dado("maritaca")] |> mapa(prefixa("á\\u0000")) '
            '|> junta(",") |> Terminal.escreva\n',
            encoding="utf-8",
        )
        codigo = self.pasta / "teste.c"
        resultado = self.comando(
            "compile", self.fonte, "--emit-c", "-o", codigo,
            env=os.environ | {"CC": "comando-que-nao-existe"},
        )
        self.assertEqual(resultado.returncode, 0, resultado.stderr)
        cc = shlex.split(os.environ.get("CC", "clang" if os.name == "nt" else "cc"))
        compilacao = subprocess.run(
            [*cc, "-std=c11", "-pedantic-errors", "-O2", codigo, "-o", self.binario],
            capture_output=True, timeout=20,
        )
        self.assertEqual(compilacao.returncode, 0, compilacao.stderr)
        resultado = self.roda_binario()
        self.assertEqual(resultado.returncode, 0, resultado.stderr)
        self.assertEqual(resultado.stdout, "á\0arara,á\0maritaca\n".encode())

    def test_tipo_incorreto_preserva_artefato_anterior(self):
        self.fonte.write_text(
            'tipo Sinal = Alarme | Silencio\n'
            'fun descreve(sinal: Sinal) -> Texto =\n'
            '  escolha sinal\n'
            '    Alarme -> "Alarme"\n',
            encoding="utf-8",
        )
        self.binario.write_bytes(b"artefato anterior")
        resultado = self.comando("compile", self.fonte, "-o", self.binario)
        self.assertEqual(resultado.returncode, 1)
        self.assertIn("Missing patterns: Silencio", resultado.stderr)
        self.assertEqual(self.binario.read_bytes(), b"artefato anterior")

    def test_estouro_inteiro(self):
        self.fonte.write_text("(-9223372036854775808) * -1\n")
        compilacao = self.comando("compile", self.fonte, "-o", self.binario)
        self.assertEqual(compilacao.returncode, 0, compilacao.stderr)
        resultado = self.roda_binario()
        self.assertEqual(resultado.returncode, 1)
        self.assertIn(b"Result exceeds the Inteiro range", resultado.stderr)

    def test_compila_grafo_de_modulos_em_um_executavel(self):
        programa = RAIZ / "exemplos" / "modular" / "main.mari"
        compilacao = self.comando("compile", programa, "--output", self.binario)
        self.assertEqual(compilacao.returncode, 0, compilacao.stderr)
        self.assertEqual(list(self.pasta.iterdir()), [self.binario])
        resultado = self.roda_binario("já chegou", "alarme")
        self.assertEqual(resultado.returncode, 0, resultado.stderr)
        self.assertEqual(resultado.stdout.decode(), "Heard: já chegou\nBack to the perch!\n")

    def test_isola_nomes_locais_de_modulos(self):
        for nome, texto in (("primeiro", "one"), ("segundo", "two")):
            self.pasta.joinpath(f"{nome}.mari").write_text(
                f'module {nome}\n'
                f'tipo Dado = Dado(texto: Texto)\n'
                f'fun valor() -> Dado = Dado("{texto}")\n'
                'export fun mensagem() -> Texto =\n'
                '  escolha valor()\n'
                '    Dado(texto) -> texto\n',
                encoding="utf-8",
            )
        self.fonte.write_text(
            'import primeiro\nimport segundo\n'
            'Terminal.escreva(primeiro.mensagem() ++ segundo.mensagem())\n',
            encoding="utf-8",
        )
        resultado = self.comando("run", self.fonte)
        self.assertEqual(resultado.returncode, 0, resultado.stderr)
        self.assertEqual(resultado.stdout, "onetwo\n")

    def test_diagnostica_arquivo_importado(self):
        modulo = self.pasta / "com_erro.mari"
        modulo.write_text('module com_erro\nexport fun mensagem() -> Texto = 42\n', encoding="utf-8")
        self.fonte.write_text("import com_erro\n", encoding="utf-8")
        resultado = self.comando("check", self.fonte)
        self.assertEqual(resultado.returncode, 1)
        self.assertIn(f"{modulo.resolve()}:2:", resultado.stderr)
        self.assertIn("Expected Texto, found Inteiro.", resultado.stderr)

    def test_importacao_privada_ausente_e_ciclica(self):
        modulo = self.pasta / "dependencia.mari"
        modulo.write_text('module dependencia\nfun mensagem() -> Texto = "private"\n', encoding="utf-8")
        for fonte, erro in [
            ("import dependencia\ndependencia.mensagem()\n", "'dependencia.mensagem' is private"),
            ("import ausente\n", "Cannot load module 'ausente'"),
        ]:
            with self.subTest(fonte=fonte):
                self.fonte.write_text(fonte, encoding="utf-8")
                resultado = self.comando("check", self.fonte)
                self.assertEqual(resultado.returncode, 1)
                self.assertIn(erro, resultado.stderr)
        self.fonte.write_text("module teste\nimport dependencia\n", encoding="utf-8")
        modulo.write_text("module dependencia\nimport teste\n", encoding="utf-8")
        resultado = self.comando("check", self.fonte)
        self.assertEqual(resultado.returncode, 1)
        self.assertIn("Import cycle: teste -> dependencia -> teste", resultado.stderr)


if __name__ == "__main__":
    unittest.main()
