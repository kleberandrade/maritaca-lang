from dataclasses import dataclass

from . import sintaxe as s


@dataclass(frozen=True)
class Tipo:
    nome: str
    argumentos: tuple = ()

    def __str__(self):
        nome = self.nome.removeprefix("@<entry>.").removeprefix("@")
        if not self.argumentos:
            return nome
        return f"{nome}<{', '.join(map(str, self.argumentos))}>"


class Variavel:
    destino = None

    def __str__(self):
        return str(self.destino) if self.destino is not None else "inferred type"


INTEIRO = Tipo("Inteiro")
TEXTO = Tipo("Texto")
LOGICO = Tipo("Logico")
UNIDADE = Tipo("Unidade")
INTEIRO_MINIMO = -(2**63)
INTEIRO_MAXIMO = 2**63 - 1


def lista(item):
    return Tipo("Lista", (item,))


def acao(item):
    return Tipo("Acao", (item,))


def funcao(*tipos):
    return Tipo("Funcao", tipos)


# As fábricas de tipos dão variáveis independentes a cada uso de uma função genérica.
def tipo_mapa():
    entrada, saida = Variavel(), Variavel()
    return funcao(lista(entrada), funcao(entrada, saida), lista(saida))


def tipo_filtra():
    item = Variavel()
    return funcao(lista(item), funcao(item, LOGICO), lista(item))


def tipo_dobra():
    item, acumulador = Variavel(), Variavel()
    return funcao(lista(item), acumulador, funcao(acumulador, item, acumulador), acumulador)


def tipo_encadeia():
    entrada, saida = Variavel(), Variavel()
    return funcao(acao(entrada), funcao(entrada, acao(saida)), acao(saida))


def tipo_acao_valor():
    item = Variavel()
    return funcao(item, acao(item))


PRELUDIO = {
    "mapa": tipo_mapa,
    "filtra": tipo_filtra,
    "dobra": tipo_dobra,
    "junta": lambda: funcao(lista(TEXTO), TEXTO, TEXTO),
    "Acao.valor": tipo_acao_valor,
    "Acao.encadeia": tipo_encadeia,
    "Terminal.argumentos": lambda: funcao(acao(lista(TEXTO))),
    "Terminal.escreva": lambda: funcao(TEXTO, acao(UNIDADE)),
}


def resolvido(tipo):
    while isinstance(tipo, Variavel) and tipo.destino is not None:
        tipo = tipo.destino
    return tipo


def contem(tipo, variavel):
    tipo = resolvido(tipo)
    if isinstance(tipo, Variavel):
        return tipo is variavel
    return any(contem(arg, variavel) for arg in tipo.argumentos)


def unifica(esperado, encontrado, ponto):
    esperado, encontrado = resolvido(esperado), resolvido(encontrado)
    if esperado is encontrado:
        return
    if isinstance(esperado, Variavel) and not contem(encontrado, esperado):
        esperado.destino = encontrado
    elif isinstance(encontrado, Variavel) and not contem(esperado, encontrado):
        encontrado.destino = esperado
    elif isinstance(esperado, Tipo) and isinstance(encontrado, Tipo) and (
        esperado.nome == encontrado.nome and len(esperado.argumentos) == len(encontrado.argumentos)
    ):
        for a, b in zip(esperado.argumentos, encontrado.argumentos):
            unifica(a, b, ponto)
    else:
        raise s.ErroMaritaca(ponto, f"Expected {esperado}, found {encontrado}.")


def chamada_pipeline(no):
    if isinstance(no.direita, s.Chamada):
        return s.Chamada(no.ponto, no.direita.funcao, (no.esquerda, *no.direita.argumentos))
    return s.Chamada(no.ponto, no.direita, (no.esquerda,))


def vincula(ambiente, pontos, tipos):
    vistos = set()
    local = ambiente.copy()
    for ponto, tipo in zip(pontos, tipos):
        if ponto.texto == "_":
            continue
        if ponto.texto in vistos:
            raise s.ErroMaritaca(ponto, f"Duplicate name: {ponto.texto}.")
        vistos.add(ponto.texto)
        local[ponto.texto] = tipo
    return local


class Verificador:
    def __init__(self):
        nativos = (INTEIRO, TEXTO, LOGICO, UNIDADE)
        self.aridades = {tipo.nome: 0 for tipo in nativos} | {"Lista": 1, "Acao": 1, "Funcao": None}
        self.globais = {}
        self.construtores = {}
        self.variantes = {}
        self.igualdades = []

    def anotacao(self, no):
        nome = no.ponto.chave
        if nome not in self.aridades:
            raise s.ErroMaritaca(no.ponto, f"Unknown type: {no.ponto.texto}.")
        aridade = self.aridades[nome]
        if aridade is None and not no.argumentos:
            raise s.ErroMaritaca(no.ponto, "Funcao requires at least a return type.")
        if aridade is not None and aridade != len(no.argumentos):
            raise s.ErroMaritaca(no.ponto, f"{no.ponto.texto} expects {aridade} type argument(s).")
        return Tipo(nome, tuple(map(self.anotacao, no.argumentos)))

    def global_(self, ponto, tipo):
        if ponto.chave in self.globais or ponto.texto in PRELUDIO or ponto.texto == "_":
            raise s.ErroMaritaca(ponto, f"Name unavailable: {ponto.texto}.")
        self.globais[ponto.chave] = tipo

    def programa(self, programa):
        for variante in programa.variantes:
            nome = variante.ponto.chave
            if nome in self.aridades or variante.ponto.texto in self.aridades or not variante.ponto.texto[0].isupper():
                raise s.ErroMaritaca(variante.ponto, "Use a unique type name beginning with an uppercase letter.")
            self.aridades[nome] = 0
        for variante in programa.variantes:
            tipo = Tipo(variante.ponto.chave)
            self.variantes[tipo.nome] = {}
            for construtor in variante.construtores:
                ponto = construtor.ponto
                if not ponto.texto[0].isupper():
                    raise s.ErroMaritaca(ponto, "Constructor names must begin with an uppercase letter.")
                pontos = [nome for nome, _ in construtor.campos]
                campos = tuple(self.anotacao(anotacao) for _, anotacao in construtor.campos)
                vincula({}, pontos, campos)
                self.global_(ponto, funcao(*campos, tipo) if campos else tipo)
                self.construtores[ponto.chave] = (tipo, campos)
                self.variantes[tipo.nome][ponto.chave] = campos
        for declaracao in programa.funcoes:
            parametros = [self.anotacao(tipo) for _, tipo in declaracao.parametros]
            retorno = self.anotacao(declaracao.retorno)
            self.global_(declaracao.ponto, funcao(*parametros, retorno))
        for declaracao in programa.funcoes:
            *parametros, retorno = self.globais[declaracao.ponto.chave].argumentos
            nomes = [ponto for ponto, _ in declaracao.parametros]
            ambiente = vincula(self.globais, nomes, parametros)
            unifica(retorno, self.expressao(declaracao.corpo, ambiente), declaracao.corpo.ponto)
        resultado = self.expressao(programa.entrada, self.globais) if programa.entrada else UNIDADE
        for tipo, ponto in self.igualdades:
            if resolvido(tipo) not in (INTEIRO, TEXTO, LOGICO):
                raise s.ErroMaritaca(ponto, "Equality supports Inteiro, Texto and Logico values.")
        return resolvido(resultado)

    def expressao(self, no, ambiente):
        match no:
            case s.Nome(ponto, nome):
                if ponto.chave in ambiente:
                    return ambiente[ponto.chave]
                if nome in PRELUDIO:
                    return PRELUDIO[nome]()
                raise s.ErroMaritaca(ponto, f"Unknown name: {nome}.")
            case s.Literal(ponto, valor):
                if type(valor) is int and not INTEIRO_MINIMO <= valor <= INTEIRO_MAXIMO:
                    raise s.ErroMaritaca(ponto, "Integer literal exceeds the signed 64-bit range.")
                return {bool: LOGICO, str: TEXTO, int: INTEIRO}[type(valor)]
            case s.Lista(ponto, itens):
                tipo = Variavel()
                for item in itens:
                    unifica(tipo, self.expressao(item, ambiente), item.ponto)
                return lista(tipo)
            case s.Lambda(_, parametros, corpo):
                tipos = [Variavel() for _ in parametros]
                return funcao(*tipos, self.expressao(corpo, vincula(ambiente, parametros, tipos)))
            case s.Chamada(ponto, chamada, argumentos):
                tipo = self.expressao(chamada, ambiente)
                encontrado = resolvido(tipo)
                if isinstance(encontrado, Tipo) and encontrado.nome == "Funcao":
                    *parametros, retorno = encontrado.argumentos
                    if len(parametros) != len(argumentos):
                        raise s.ErroMaritaca(ponto, f"Expected {len(parametros)} argument(s), got {len(argumentos)}.")
                    for parametro, argumento in zip(parametros, argumentos):
                        unifica(parametro, self.expressao(argumento, ambiente), argumento.ponto)
                    return retorno
                retorno = Variavel()
                tipos = [self.expressao(arg, ambiente) for arg in argumentos]
                unifica(funcao(*tipos, retorno), tipo, ponto)
                return retorno
            case s.Condicao(_, teste, sim, nao):
                unifica(LOGICO, self.expressao(teste, ambiente), teste.ponto)
                tipo = self.expressao(sim, ambiente)
                unifica(tipo, self.expressao(nao, ambiente), nao.ponto)
                return tipo
            case s.Binario(ponto, esquerda, direita):
                if ponto.classe == "|>":
                    return self.expressao(chamada_pipeline(no), ambiente)
                a, b = self.expressao(esquerda, ambiente), self.expressao(direita, ambiente)
                if ponto.classe in {"==", "!="}:
                    unifica(a, b, ponto)
                    self.igualdades.append((a, ponto))
                    return LOGICO
                tipo = TEXTO if ponto.classe == "++" else INTEIRO
                unifica(tipo, a, esquerda.ponto)
                unifica(tipo, b, direita.ponto)
                return LOGICO if ponto.classe in {"<", ">", "<=", ">="} else tipo
            case s.Escolha(ponto, valor, bracos):
                return self.escolha(ponto, self.expressao(valor, ambiente), bracos, ambiente)
            case _:
                raise AssertionError(no)

    def escolha(self, ponto, tipo, bracos, ambiente):
        vistos = set()
        resultado = Variavel()
        for braco in bracos:
            nome = braco.ponto.chave
            if "_" in vistos or nome in vistos:
                raise s.ErroMaritaca(braco.ponto, f"Unreachable pattern: {braco.ponto.texto}.")
            vistos.add(nome)
            if nome == "_":
                campos = ()
            else:
                if nome not in self.construtores:
                    raise s.ErroMaritaca(braco.ponto, f"Unknown constructor: {braco.ponto.texto}.")
                variante, campos = self.construtores[nome]
                unifica(variante, tipo, braco.ponto)
            if len(braco.campos) != len(campos):
                raise s.ErroMaritaca(braco.ponto, f"{braco.ponto.texto} expects {len(campos)} field(s).")
            local = vincula(ambiente, braco.campos, campos)
            unifica(resultado, self.expressao(braco.corpo, local), braco.corpo.ponto)
        if "_" not in vistos:
            faltam = self.variantes[resolvido(tipo).nome].keys() - vistos
            if faltam:
                nomes = sorted(nome.rsplit(".", 1)[-1] for nome in faltam)
                raise s.ErroMaritaca(ponto, f"Missing patterns: {', '.join(nomes)}.")
        return resultado
