from pathlib import Path
import shlex
import subprocess
from tempfile import TemporaryDirectory
import os

from . import sintaxe as s
from .tipos import INTEIRO_MINIMO, PRELUDIO, chamada_pipeline


NATIVAS = {
    "mapa": "mapa",
    "filtra": "filtra",
    "dobra": "dobra",
    "junta": "junta",
    "Acao.valor": "valor",
    "Acao.encadeia": "encadeia",
    "Terminal.argumentos": "argumentos",
    "Terminal.escreva": "escreva",
}


def vetor(valores):
    return "(const Valor[]){" + ", ".join(valores) + "}" if valores else "NULL"


def literal(valor):
    if type(valor) is bool:
        return f"mr_logico({'true' if valor else 'false'})"
    if type(valor) is int:
        if valor == INTEIRO_MINIMO:
            return "mr_inteiro(INT64_MIN)"
        sinal = "-" if valor < 0 else ""
        return f"mr_inteiro({sinal}INT64_C({abs(valor)}))"
    dados = valor.encode("utf-8")
    sequencia = "".join(f"\\{byte:03o}" for byte in dados)
    return f'mr_texto({len(dados)}, "{sequencia}")'


class Bloco:
    def __init__(self, recuo=1):
        self.recuo = recuo
        self.linhas = []

    def escreva(self, linha):
        self.linhas.append("    " * self.recuo + linha)

    def abre(self, linha):
        self.escreva(linha + " {")
        self.recuo += 1

    def fecha(self):
        self.recuo -= 1
        self.escreva("}")

    def fonte(self):
        return "\n".join(self.linhas)


class Gerador:
    def __init__(self):
        assert PRELUDIO.keys() == NATIVAS.keys()
        self.globais = {
            nome: f"mr_funcao(mr_nativa_{nativa}, NULL)"
            for nome, nativa in NATIVAS.items()
        }
        self.tags = {}
        self.definicoes = []
        self.contador = 0

    def nome(self, prefixo):
        self.contador += 1
        return f"{prefixo}_{self.contador}"

    def temporario(self, bloco, expressao):
        nome = self.nome("valor")
        bloco.escreva(f"Valor {nome} = {expressao};")
        return nome

    def assinatura(self, codigo):
        return f"static Valor {codigo}(Execucao *exec, const Valor *capturas, const Valor *args)"

    def funcao(self, codigo, parametros, capturas, corpo):
        ambiente = {nome: f"capturas[{i}]" for i, nome in enumerate(capturas)}
        ambiente.update({
            parametro.texto: f"args[{i}]"
            for i, parametro in enumerate(parametros)
            if parametro.texto != "_"
        })
        bloco = Bloco()
        bloco.escreva("(void)exec; (void)capturas; (void)args;")
        retorno = self.expressao(corpo, ambiente, bloco)
        bloco.escreva(f"return {retorno};")
        self.definicoes.append((self.assinatura(codigo), bloco.fonte()))

    def programa(self, programa):
        for variante in programa.variantes:
            for construtor in variante.construtores:
                nome = construtor.ponto.chave
                tag = len(self.tags) + 1
                self.tags[nome] = tag
                if construtor.campos:
                    codigo = self.nome("construtor")
                    corpo = (
                        "    (void)capturas;\n"
                        f"    return mr_variante(exec, {tag}, {len(construtor.campos)}, args);"
                    )
                    self.definicoes.append((self.assinatura(codigo), corpo))
                    self.globais[nome] = f"mr_funcao({codigo}, NULL)"
                else:
                    self.globais[nome] = f"mr_variante(exec, {tag}, 0, NULL)"
        codigos = []
        for funcao in programa.funcoes:
            codigo = self.nome("funcao")
            codigos.append(codigo)
            self.globais[funcao.ponto.chave] = f"mr_funcao({codigo}, NULL)"
        for codigo, funcao in zip(codigos, programa.funcoes):
            self.funcao(codigo, [ponto for ponto, _ in funcao.parametros], (), funcao.corpo)
        entrada = Bloco()
        if programa.entrada is not None:
            resultado = self.expressao(programa.entrada, {}, entrada)
            entrada.escreva(f"mr_executa(exec, {resultado});")
        prototipos = "\n".join(assinatura + ";" for assinatura, _ in self.definicoes)
        definicoes = "\n\n".join(
            assinatura + " {\n" + corpo + "\n}"
            for assinatura, corpo in self.definicoes
        )
        return f"{prototipos}\n\n{definicoes}\n\nvoid mr_programa(Execucao *exec) {{\n{entrada.fonte()}\n}}\n"

    def expressao(self, no, ambiente, bloco):
        match no:
            case s.Nome(ponto, _):
                nome = ponto.chave
                return ambiente[nome] if nome in ambiente else self.globais[nome]
            case s.Literal(_, valor):
                return literal(valor)
            case s.Lista(_, itens):
                valores = [self.expressao(item, ambiente, bloco) for item in itens]
                tamanho = len(valores)
                return self.temporario(bloco, f"mr_lista({tamanho}, mr_copia(exec, {tamanho}, {vetor(valores)}))")
            case s.Chamada(_, funcao, argumentos):
                chamada = self.expressao(funcao, ambiente, bloco)
                valores = [self.expressao(arg, ambiente, bloco) for arg in argumentos]
                return self.temporario(bloco, f"mr_chama(exec, {chamada}, {vetor(valores)})")
            case s.Lambda(_, parametros, corpo):
                codigo = self.nome("lambda")
                self.funcao(codigo, parametros, ambiente, corpo)
                copia = f"mr_copia(exec, {len(ambiente)}, {vetor(list(ambiente.values()))})"
                return self.temporario(bloco, f"mr_funcao({codigo}, {copia})")
            case s.Condicao(_, teste, sim, nao):
                condicao = self.expressao(teste, ambiente, bloco)
                resultado = self.nome("resultado")
                bloco.escreva(f"Valor {resultado};")
                bloco.abre(f"if (({condicao}).dado.logico)")
                valor = self.expressao(sim, ambiente, bloco)
                bloco.escreva(f"{resultado} = {valor};")
                bloco.fecha()
                bloco.abre("else")
                valor = self.expressao(nao, ambiente, bloco)
                bloco.escreva(f"{resultado} = {valor};")
                bloco.fecha()
                return resultado
            case s.Binario(ponto, esquerda, direita):
                if ponto.classe == "|>":
                    return self.expressao(chamada_pipeline(no), ambiente, bloco)
                a = self.expressao(esquerda, ambiente, bloco)
                b = self.expressao(direita, ambiente, bloco)
                return self.temporario(bloco, self.operacao(ponto, a, b))
            case s.Escolha(_, valor, bracos):
                return self.escolha(valor, bracos, ambiente, bloco)
            case _:
                raise AssertionError(no)

    def escolha(self, valor, bracos, ambiente, bloco):
        conhecido = self.expressao(valor, ambiente, bloco)
        if bracos[0].ponto.texto == "_":
            bloco.escreva(f"(void)({conhecido});")
            return self.expressao(bracos[0].corpo, ambiente, bloco)
        dado = self.temporario(bloco, conhecido)
        resultado = self.nome("resultado")
        bloco.escreva(f"Valor {resultado};")
        bloco.abre(f"switch ({dado}.dado.variante.tag)")
        for braco in bracos:
            tag = self.tags.get(braco.ponto.chave)
            bloco.abre("default:" if tag is None else f"case {tag}:")
            local = ambiente | {
                campo.texto: f"{dado}.dado.variante.campos[{i}]"
                for i, campo in enumerate(braco.campos)
                if campo.texto != "_"
            }
            retorno = self.expressao(braco.corpo, local, bloco)
            bloco.escreva(f"{resultado} = {retorno};")
            bloco.escreva("break;")
            bloco.fecha()
        if bracos[-1].ponto.texto != "_":
            bloco.escreva('default: mr_falha(exec, "Invalid variant.");')
        bloco.fecha()
        return resultado

    def operacao(self, ponto, a, b):
        op = ponto.classe
        if op in {"+", "-", "*"}:
            return f"mr_calcula(exec, '{op}', {a}, {b}, {ponto.linha}, {ponto.coluna})"
        if op == "++":
            return f"mr_concatena(exec, {a}, {b})"
        if op in {"==", "!="}:
            nega = "!" if op == "!=" else ""
            return f"mr_logico({nega}mr_iguais({a}, {b}))"
        return f"mr_logico(({a}).dado.inteiro {op} ({b}).dado.inteiro)"


class FalhaDeCompilacao(Exception):
    pass


def gera_c(programa):
    suporte = Path(__file__).with_name("suporte.c").read_text(encoding="utf-8")
    return "/* Generated by the Maritaca compiler. */\n" + suporte + "\n" + Gerador().programa(programa)


def compile_programa(programa, destino, emitir_c=False):
    fonte = gera_c(programa)
    with TemporaryDirectory(prefix=".maritaca-", dir=destino.parent.resolve()) as temp:
        codigo = Path(temp, "programa.c")
        codigo.write_text(fonte, encoding="utf-8")
        if emitir_c:
            codigo.replace(destino)
            return
        saida = Path(temp, "programa.exe" if os.name == "nt" else "programa")
        try:
            comando = os.environ.get("CC", "clang" if os.name == "nt" else "cc")
            compilador = [comando] if Path(comando).is_file() else shlex.split(comando)
        except ValueError as erro:
            raise FalhaDeCompilacao(f"Invalid CC setting: {erro}.") from erro
        if not compilador:
            raise FalhaDeCompilacao("Set CC to a C11 compiler command.")
        try:
            processo = subprocess.run(
                [*compilador, "-std=c11", "-O2", str(codigo), "-o", str(saida)],
                capture_output=True,
                text=True,
                errors="replace",
            )
        except FileNotFoundError as erro:
            raise FalhaDeCompilacao(f"C compiler not found: {compilador[0]}.") from erro
        if processo.returncode != 0:
            detalhes = processo.stderr.strip() or processo.stdout.strip()
            raise FalhaDeCompilacao("The C compiler rejected the generated program.\n" + detalhes)
        saida.replace(destino)
