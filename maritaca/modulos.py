from dataclasses import dataclass, replace
from pathlib import Path
import re

from . import sintaxe as s


CAMINHO_MODULO = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*")
NAMESPACES_NATIVOS = {"Terminal", "Acao"}


@dataclass(frozen=True)
class Modulo:
    nome: str
    valores: dict
    tipos: dict
    variantes: dict


def declara(programa):
    tipos, valores, variantes = {}, {}, {}
    for variante in programa.variantes:
        tipos[variante.ponto.texto] = variante.publica
        for construtor in variante.construtores:
            nome = construtor.ponto.texto
            valores[nome] = variante.publica
            variantes[nome] = variante.publica
    for funcao in programa.funcoes:
        valores[funcao.ponto.texto] = funcao.publica
    return Modulo(programa.modulo.texto if programa.modulo else "<entry>", valores, tipos, variantes)


def identidade(ponto, modulo, nome=None):
    return replace(ponto, identidade=f"@{modulo.nome}.{nome or ponto.texto}")


class Escopo:
    def __init__(self, modulo, importados):
        self.modulo = modulo
        self.importados = importados

    def referencia(self, ponto, categoria):
        if "." not in ponto.texto:
            if ponto.texto in getattr(self.modulo, categoria):
                return identidade(ponto, self.modulo)
            return ponto
        alias, membro = ponto.texto.split(".", 1)
        if alias in NAMESPACES_NATIVOS:
            return ponto
        modulo = self.importados.get(alias)
        if modulo is None:
            raise s.ErroMaritaca(ponto, f"Unknown module alias '{alias}'.")
        simbolos = getattr(modulo, categoria)
        if membro not in simbolos:
            raise s.ErroMaritaca(ponto, f"Module '{modulo.nome}' has no member '{membro}' in this context.")
        if not simbolos[membro]:
            raise s.ErroMaritaca(ponto, f"'{ponto.texto}' is private.")
        return identidade(ponto, modulo, membro)

    def tipo(self, no):
        return replace(no, ponto=self.referencia(no.ponto, "tipos"),
                       argumentos=tuple(self.tipo(arg) for arg in no.argumentos))

    def anotacoes(self, pares):
        return tuple((ponto, self.tipo(tipo)) for ponto, tipo in pares)

    def expressao(self, no, locais=frozenset()):
        def resolver(item):
            return self.expressao(item, locais)

        match no:
            case s.Nome(ponto, valor):
                if valor not in locais:
                    return replace(no, ponto=self.referencia(ponto, "valores"))
            case s.Lista(_, itens):
                return replace(no, itens=tuple(map(resolver, itens)))
            case s.Chamada(_, funcao, argumentos):
                return replace(no, funcao=resolver(funcao), argumentos=tuple(map(resolver, argumentos)))
            case s.Binario(_, esquerda, direita):
                return replace(no, esquerda=resolver(esquerda), direita=resolver(direita))
            case s.Lambda(_, parametros, corpo):
                return replace(no, corpo=self.expressao(corpo, locais | {p.texto for p in parametros}))
            case s.Condicao(_, teste, sim, nao):
                return replace(no, teste=resolver(teste), sim=resolver(sim), nao=resolver(nao))
            case s.Escolha(_, valor, bracos):
                return replace(no, valor=resolver(valor), bracos=tuple(
                    replace(braco, ponto=self.referencia(braco.ponto, "variantes"),
                            corpo=self.expressao(braco.corpo, locais | {p.texto for p in braco.campos}))
                    for braco in bracos
                ))
        return no

    def programa(self, unidade):
        variantes = tuple(
            replace(variante, ponto=identidade(variante.ponto, self.modulo), construtores=tuple(
                replace(construtor, ponto=identidade(construtor.ponto, self.modulo),
                        campos=self.anotacoes(construtor.campos))
                for construtor in variante.construtores
            ))
            for variante in unidade.variantes
        )
        funcoes = tuple(
            replace(funcao, ponto=identidade(funcao.ponto, self.modulo),
                    parametros=self.anotacoes(funcao.parametros), retorno=self.tipo(funcao.retorno),
                    corpo=self.expressao(funcao.corpo, {p.texto for p, _ in funcao.parametros}))
            for funcao in unidade.funcoes
        )
        entrada = self.expressao(unidade.entrada) if unidade.entrada is not None else None
        return s.Programa(variantes, funcoes, entrada)


class Projeto:
    def __init__(self, entrada):
        self.entrada = entrada.resolve()
        self.raiz = self.entrada.parent
        self.fontes = {}
        self.modulos = {}
        self.nomes = {}
        self.pilha = {}
        self.variantes = []
        self.funcoes = []

    def carrega(self, arquivo, importacao=None):
        nome = importacao.texto if importacao else None
        if arquivo in self.pilha:
            ciclo = (*self.pilha.values(), nome)
            raise s.ErroMaritaca(importacao, "Import cycle: " + " -> ".join(ciclo) + ".")
        if arquivo in self.modulos:
            modulo = self.modulos[arquivo]
            if modulo.nome != nome:
                raise s.ErroMaritaca(importacao, f"Expected module '{nome}', found '{modulo.nome}'.")
            return modulo

        try:
            fonte = arquivo.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as erro:
            if importacao:
                raise s.ErroMaritaca(importacao, f"Cannot load module '{nome}' from '{arquivo}': {erro}") from erro
            raise
        self.fontes[arquivo] = fonte
        unidade = s.Parser(fonte, arquivo).programa()
        if unidade.modulo and not CAMINHO_MODULO.fullmatch(unidade.modulo.texto):
            raise s.ErroMaritaca(unidade.modulo, "Module names use lowercase ASCII letters, digits and underscores.")
        modulo = declara(unidade)
        if importacao and modulo.nome != nome:
            ponto = unidade.modulo or s.Token("", "", 1, 1, arquivo)
            raise s.ErroMaritaca(ponto, f"This file must declare 'module {nome}'.")
        if importacao and unidade.entrada is not None:
            raise s.ErroMaritaca(unidade.entrada.ponto, "Only the entry file can have a top-level expression.")
        anterior = self.nomes.get(modulo.nome)
        if anterior is not None and anterior != arquivo:
            raise s.ErroMaritaca(unidade.modulo or importacao, f"Module '{modulo.nome}' is also declared in '{anterior}'.")
        self.nomes[modulo.nome] = arquivo
        self.pilha[arquivo] = modulo.nome
        importados = {}
        for item in unidade.importacoes:
            nome = item.ponto.texto
            if not CAMINHO_MODULO.fullmatch(nome):
                raise s.ErroMaritaca(item.ponto, "Invalid module name.")
            alias = item.alias.texto if item.alias else nome.split(".")[-1]
            if alias in importados or alias in NAMESPACES_NATIVOS or alias == "_":
                raise s.ErroMaritaca(item.alias or item.ponto, f"Module alias '{alias}' is already in use or reserved.")
            caminho = self.raiz.joinpath(*nome.split(".")).with_suffix(".mari").resolve()
            if not caminho.is_relative_to(self.raiz):
                raise s.ErroMaritaca(item.ponto, "Imported modules must be inside the project directory.")
            importados[alias] = self.carrega(caminho, item.ponto)
        vinculada = Escopo(modulo, importados).programa(unidade)
        self.variantes.extend(vinculada.variantes)
        self.funcoes.extend(vinculada.funcoes)
        self.pilha.pop(arquivo)
        self.modulos[arquivo] = modulo
        if importacao is None:
            return s.Programa(tuple(self.variantes), tuple(self.funcoes), vinculada.entrada)
        return modulo

    def programa(self):
        return self.carrega(self.entrada)
