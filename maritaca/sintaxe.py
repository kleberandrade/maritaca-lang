from dataclasses import dataclass
import json
import re
from pathlib import Path


@dataclass(frozen=True)
class Token:
    classe: str
    texto: str
    linha: int
    coluna: int
    arquivo: Path | None = None
    identidade: str | None = None

    @property
    def chave(self):
        return self.identidade or self.texto


class ErroMaritaca(Exception):
    def __init__(self, token, mensagem):
        super().__init__(mensagem)
        self.token = token


PADRAO = re.compile(
    r'(?P<espaco> +)|(?P<comentario>\#.*)|(?P<texto>"(?:[^"\\\r\n]|\\.)*")'
    r'|(?P<numero>[0-9]+)|(?P<nome>[^\W\d]\w*)'
    r'|(?P<simbolo>\|>|->|\+\+|==|!=|<=|>=|[|=+*()/,.:<>\[\]-])'
)
RESERVADAS = {"tipo", "fun", "escolha", "se", "entao", "senao", "verdadeiro", "falso",
              "module", "import", "as", "export"}


def tokens(fonte, arquivo=None):
    def token(classe, texto, linha, coluna):
        return Token(classe, texto, linha, coluna, arquivo)

    linhas = fonte.split("\n")
    recuos = [0]
    delimitadores = []
    pontos = []
    for linha, texto in enumerate(linhas, 1):
        texto = texto.removesuffix("\r")
        inicio = len(texto) - len(texto.lstrip(" "))
        if not texto[inicio:] or texto[inicio] == "#":
            continue
        if not delimitadores:
            if inicio > recuos[-1]:
                recuos.append(inicio)
                pontos.append(token("recuo", "", linha, inicio + 1))
            while inicio < recuos[-1]:
                recuos.pop()
                pontos.append(token("desrecuo", "", linha, inicio + 1))
            if inicio != recuos[-1]:
                raise ErroMaritaca(token("", "", linha, inicio + 1), "Inconsistent indentation.")
        cursor = inicio
        while cursor < len(texto):
            parte = PADRAO.match(texto, cursor)
            if parte is None:
                mensagem = "Use spaces for indentation." if texto[cursor] == "\t" else "Unexpected character."
                raise ErroMaritaca(token("", texto[cursor], linha, cursor + 1), mensagem)
            classe, valor = parte.lastgroup, parte[0]
            cursor = parte.end()
            if classe in {"espaco", "comentario"}:
                continue
            if classe == "simbolo" or classe == "nome" and valor in RESERVADAS:
                classe = valor
            ponto = token(classe, valor, linha, parte.start() + 1)
            if valor in {"(", "["}:
                delimitadores.append(ponto)
            if valor in {")", "]"}:
                if not delimitadores or delimitadores[-1].texto != {")": "(", "]": "["}[valor]:
                    raise ErroMaritaca(ponto, "Closing delimiter has no matching opener.")
                delimitadores.pop()
            pontos.append(ponto)
        if not delimitadores:
            pontos.append(token("linha", "", linha, len(texto) + 1))
    if delimitadores:
        raise ErroMaritaca(delimitadores[-1], "Unclosed delimiter.")
    for _ in recuos[1:]:
        pontos.append(token("desrecuo", "", len(linhas), 1))
    pontos.append(token("fim", "", len(linhas), len(linhas[-1]) + 1))
    return pontos


@dataclass(frozen=True)
class No:
    ponto: Token


@dataclass(frozen=True)
class Tipo(No):
    argumentos: tuple = ()


@dataclass(frozen=True)
class Nome(No):
    valor: str


@dataclass(frozen=True)
class Literal(No):
    valor: object


@dataclass(frozen=True)
class Lista(No):
    itens: tuple


@dataclass(frozen=True)
class Chamada(No):
    funcao: No
    argumentos: tuple


@dataclass(frozen=True)
class Binario(No):
    esquerda: No
    direita: No


@dataclass(frozen=True)
class Lambda(No):
    parametros: tuple
    corpo: No


@dataclass(frozen=True)
class Condicao(No):
    teste: No
    sim: No
    nao: No


@dataclass(frozen=True)
class Braco(No):
    campos: tuple
    corpo: No


@dataclass(frozen=True)
class Escolha(No):
    valor: No
    bracos: tuple


@dataclass(frozen=True)
class Funcao(No):
    parametros: tuple
    retorno: Tipo
    corpo: No
    publica: bool = False


@dataclass(frozen=True)
class Construtor(No):
    campos: tuple


@dataclass(frozen=True)
class Variante(No):
    construtores: tuple
    publica: bool = False


@dataclass(frozen=True)
class Importacao(No):
    alias: Token | None


@dataclass(frozen=True)
class Programa:
    variantes: tuple
    funcoes: tuple
    entrada: No | None
    modulo: Token | None = None
    importacoes: tuple = ()


PRECEDENCIA = {"|>": 1, "==": 2, "!=": 2, "<": 3, ">": 3, "<=": 3,
               ">=": 3, "++": 4, "+": 4, "-": 4, "*": 5}


def inteiro(ponto):
    try:
        return int(ponto.texto)
    except ValueError as erro:
        raise ErroMaritaca(ponto, "Integer literal is too large.") from erro


class Parser:
    def __init__(self, fonte, arquivo=None):
        self.tokens = tokens(fonte, arquivo)
        self.posicao = 0

    @property
    def atual(self):
        return self.tokens[self.posicao]

    def consome(self, classe):
        if self.atual.classe == classe:
            ponto = self.atual
            self.posicao += 1
            return ponto
        return None

    def exige(self, classe):
        ponto = self.consome(classe)
        if ponto is None:
            esperado = {"linha": "end of line", "nome": "a name", "fim": "end of file",
                        "recuo": "an indented block", "desrecuo": "end of block"}.get(classe, repr(classe))
            raise ErroMaritaca(self.atual, f"Expected {esperado}.")
        return ponto

    def termina_linha(self):
        if self.tokens[self.posicao - 1].classe != "desrecuo":
            self.exige("linha")

    def separados(self, ler, fechar):
        itens = []
        if not self.consome(fechar):
            while True:
                itens.append(ler())
                if self.consome(fechar):
                    break
                self.exige(",")
                if self.consome(fechar):
                    break
        return tuple(itens)

    def programa(self):
        modulo = None
        if self.consome("module"):
            modulo = self.nome_qualificado()
            self.exige("linha")
        importacoes = []
        while self.consome("import"):
            nome = self.nome_qualificado()
            alias = self.exige("nome") if self.consome("as") else None
            self.exige("linha")
            importacoes.append(Importacao(nome, alias))
        variantes, funcoes = [], []
        while True:
            exporta = self.consome("export")
            if self.consome("tipo"):
                variantes.append(self.variante(exporta is not None))
            elif self.atual.classe == "fun" and self.tokens[self.posicao + 1].classe == "nome":
                self.exige("fun")
                funcoes.append(self.funcao(exporta is not None))
            elif exporta:
                raise ErroMaritaca(exporta, "Expected a type or function declaration after 'export'.")
            else:
                break
        entrada = None
        if self.atual.classe != "fim":
            entrada = self.expressao()
            self.termina_linha()
        self.exige("fim")
        return Programa(tuple(variantes), tuple(funcoes), entrada, modulo, tuple(importacoes))

    def nome_qualificado(self, primeiro=None):
        ponto = primeiro or self.exige("nome")
        partes = [ponto.texto]
        while self.consome("."):
            partes.append(self.exige("nome").texto)
        return Token("nome", ".".join(partes), ponto.linha, ponto.coluna, ponto.arquivo)

    def nome_e_tipo(self):
        nome = self.exige("nome")
        self.exige(":")
        return nome, self.tipo()

    def tipo(self):
        nome = self.nome_qualificado()
        argumentos = self.separados(self.tipo, ">") if self.consome("<") else ()
        return Tipo(nome, argumentos)

    def construtor(self):
        nome = self.exige("nome")
        campos = self.separados(self.nome_e_tipo, ")") if self.consome("(") else ()
        return Construtor(nome, campos)

    def variante(self, publica):
        nome = self.exige("nome")
        self.exige("=")
        if self.consome("linha"):
            self.exige("recuo")
            construtores = []
            while self.consome("|"):
                construtores.append(self.construtor())
                self.exige("linha")
            if not construtores:
                raise ErroMaritaca(self.atual, "Declare a variant starting with '|'.")
            self.exige("desrecuo")
        else:
            self.consome("|")
            construtores = [self.construtor()]
            while self.consome("|"):
                construtores.append(self.construtor())
            self.exige("linha")
        return Variante(nome, tuple(construtores), publica)

    def funcao(self, publica):
        nome = self.exige("nome")
        self.exige("(")
        parametros = self.separados(self.nome_e_tipo, ")")
        self.exige("->")
        retorno = self.tipo()
        self.exige("=")
        corpo = self.corpo()
        self.termina_linha()
        return Funcao(nome, parametros, retorno, corpo, publica)

    def corpo(self, permite_pipeline=True):
        if not self.consome("linha"):
            return self.expressao(permite_pipeline=permite_pipeline)
        self.exige("recuo")
        corpo = self.expressao()
        self.termina_linha()
        self.exige("desrecuo")
        return corpo

    def expressao(self, minimo=1, permite_pipeline=True):
        esquerda = self.primaria()
        while self.consome("("):
            esquerda = Chamada(esquerda.ponto, esquerda, self.separados(self.expressao, ")"))
        while PRECEDENCIA.get(self.atual.classe, 0) >= minimo:
            operador = self.atual
            self.posicao += 1
            direita = self.expressao(PRECEDENCIA[operador.classe] + 1)
            esquerda = Binario(operador, esquerda, direita)
        if permite_pipeline and minimo == 1 and self.atual.classe == "linha":
            if self.tokens[self.posicao + 1].classe == "recuo" and self.tokens[self.posicao + 2].classe == "|>":
                self.posicao += 2
                while operador := self.consome("|>"):
                    esquerda = Binario(operador, esquerda, self.expressao(2))
                    self.exige("linha")
                self.exige("desrecuo")
        return esquerda

    def primaria(self):
        ponto = self.atual
        self.posicao += 1
        match ponto.classe:
            case "nome":
                nome = self.nome_qualificado(ponto)
                return Nome(nome, nome.texto)
            case "numero":
                return Literal(ponto, inteiro(ponto))
            case "texto":
                try:
                    valor = json.loads(ponto.texto)
                    valor.encode("utf-8")
                    return Literal(ponto, valor)
                except ValueError as erro:
                    raise ErroMaritaca(ponto, "Invalid escape sequence in string.") from erro
            case "verdadeiro" | "falso":
                return Literal(ponto, ponto.classe == "verdadeiro")
            case "-":
                if numero := self.consome("numero"):
                    return Literal(ponto, -inteiro(numero))
                return Binario(ponto, Literal(ponto, 0), self.expressao(6))
            case "[":
                return Lista(ponto, self.separados(self.expressao, "]"))
            case "(":
                valor = self.expressao()
                self.exige(")")
                return valor
            case "fun":
                self.exige("(")
                parametros = self.separados(lambda: self.exige("nome"), ")")
                self.exige("->")
                return Lambda(ponto, parametros, self.expressao(permite_pipeline=False))
            case "se":
                teste = self.expressao(permite_pipeline=False)
                self.exige("entao")
                sim = self.corpo(permite_pipeline=False)
                if self.atual.classe == "linha" and self.tokens[self.posicao + 1].classe == "senao":
                    self.exige("linha")
                self.exige("senao")
                return Condicao(ponto, teste, sim, self.corpo(permite_pipeline=False))
            case "escolha":
                valor = self.expressao(permite_pipeline=False)
                self.exige("linha")
                self.exige("recuo")
                bracos = []
                while self.atual.classe == "nome":
                    nome = self.nome_qualificado()
                    campos = self.separados(lambda: self.exige("nome"), ")") if self.consome("(") else ()
                    self.exige("->")
                    bracos.append(Braco(nome, campos, self.corpo()))
                    self.termina_linha()
                if not bracos:
                    raise ErroMaritaca(self.atual, "Expected at least one pattern.")
                self.exige("desrecuo")
                return Escolha(ponto, valor, tuple(bracos))
            case _:
                raise ErroMaritaca(ponto, "Expected an expression.")
