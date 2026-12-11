/* Maritaca runtime (SPDX-License-Identifier: MIT)

MIT License

Copyright (c) 2026 Kleber Andrade

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
*/

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct Execucao Execucao;
typedef struct Valor Valor;
typedef struct Acao Acao;
typedef Valor (*Codigo)(Execucao *, const Valor *, const Valor *);

typedef struct {
    size_t tamanho;
    const char *dados;
} Texto;

typedef struct {
    size_t tamanho;
    const Valor *itens;
} Lista;

typedef struct {
    size_t tag;
    const Valor *campos;
} Variante;

typedef struct {
    Codigo codigo;
    const Valor *capturas;
} Funcao;

typedef enum { UNIDADE, INTEIRO, LOGICO, TEXTO, LISTA, VARIANTE, FUNCAO, ACAO } Categoria;

struct Valor {
    Categoria categoria;
    union {
        int64_t inteiro;
        bool logico;
        Texto texto;
        Lista lista;
        Variante variante;
        Funcao funcao;
        const Acao *acao;
    } dado;
};

typedef enum { VALOR, ARGUMENTOS, ESCREVE, ENCADEIA } Operacao;

struct Acao {
    Operacao operacao;
    Valor entrada;
    Valor proxima;
};

typedef struct Bloco {
    struct Bloco *anterior;
    size_t usados;
    size_t capacidade;
    _Alignas(max_align_t) unsigned char dados[];
} Bloco;

struct Execucao {
    int argc;
    char **argv;
    Bloco *memoria;
};

Valor mr_unidade(void) {
    return (Valor){.categoria = UNIDADE};
}

Valor mr_inteiro(int64_t valor) {
    return (Valor){.categoria = INTEIRO, .dado.inteiro = valor};
}

Valor mr_logico(bool valor) {
    return (Valor){.categoria = LOGICO, .dado.logico = valor};
}

Valor mr_texto(size_t tamanho, const char *dados) {
    return (Valor){.categoria = TEXTO, .dado.texto = {tamanho, dados}};
}

void mr_libera(Execucao *exec) {
    while (exec->memoria != NULL) {
        Bloco *bloco = exec->memoria;
        exec->memoria = bloco->anterior;
        free(bloco);
    }
}

_Noreturn void mr_falha(Execucao *exec, const char *mensagem) {
    fprintf(stderr, "Maritaca: %s\n", mensagem);
    mr_libera(exec);
    exit(EXIT_FAILURE);
}

size_t mr_soma_tamanhos(Execucao *exec, size_t a, size_t b) {
    if (b > SIZE_MAX - a) {
        mr_falha(exec, "Memory limit exceeded.");
    }
    return a + b;
}

void *mr_reserva(Execucao *exec, size_t tamanho) {
    const size_t unidade = sizeof(max_align_t);
    size_t quantos = tamanho / unidade + (tamanho % unidade != 0);
    Bloco *bloco = exec->memoria;
    if (bloco == NULL || quantos > bloco->capacidade - bloco->usados) {
        size_t capacidade = quantos > 1024 ? quantos : 1024;
        if (capacidade > (SIZE_MAX - sizeof(Bloco)) / unidade) {
            mr_falha(exec, "Memory limit exceeded.");
        }
        bloco = malloc(sizeof(Bloco) + capacidade * unidade);
        if (bloco == NULL) {
            mr_falha(exec, "Out of memory.");
        }
        *bloco = (Bloco){.anterior = exec->memoria, .capacidade = capacidade};
        exec->memoria = bloco;
    }
    void *inicio = (unsigned char *)bloco->dados + bloco->usados * unidade;
    bloco->usados += quantos;
    return inicio;
}

Valor *mr_vetor(Execucao *exec, size_t tamanho) {
    if (tamanho > SIZE_MAX / sizeof(Valor)) {
        mr_falha(exec, "Memory limit exceeded.");
    }
    return tamanho == 0 ? NULL : mr_reserva(exec, tamanho * sizeof(Valor));
}

const Valor *mr_copia(Execucao *exec, size_t tamanho, const Valor *itens) {
    Valor *copia = mr_vetor(exec, tamanho);
    if (tamanho != 0) {
        memcpy(copia, itens, tamanho * sizeof(Valor));
    }
    return copia;
}

Valor mr_lista(size_t tamanho, const Valor *itens) {
    return (Valor){.categoria = LISTA, .dado.lista = {tamanho, itens}};
}

Valor mr_variante(Execucao *exec, size_t tag, size_t tamanho, const Valor *campos) {
    return (Valor){.categoria = VARIANTE, .dado.variante = {tag, mr_copia(exec, tamanho, campos)}};
}

Valor mr_funcao(Codigo codigo, const Valor *capturas) {
    return (Valor){.categoria = FUNCAO, .dado.funcao = {codigo, capturas}};
}

Valor mr_chama(Execucao *exec, Valor funcao, const Valor *args) {
    return funcao.dado.funcao.codigo(exec, funcao.dado.funcao.capturas, args);
}

_Noreturn void mr_estouro(Execucao *exec, size_t linha, size_t coluna) {
    fprintf(stderr, "%zu:%zu: ", linha, coluna);
    mr_falha(exec, "Result exceeds the Integer range.");
}

Valor mr_calcula(Execucao *exec, char op, Valor esquerda, Valor direita, size_t linha, size_t coluna) {
    int64_t a = esquerda.dado.inteiro;
    int64_t b = direita.dado.inteiro;
    switch (op) {
        case '+':
            if ((b > 0 && a > INT64_MAX - b) || (b < 0 && a < INT64_MIN - b)) {
                mr_estouro(exec, linha, coluna);
            }
            return mr_inteiro(a + b);
        case '-':
            if ((b > 0 && a < INT64_MIN + b) || (b < 0 && a > INT64_MAX + b)) {
                mr_estouro(exec, linha, coluna);
            }
            return mr_inteiro(a - b);
        case '*':
            if ((a > 0 && ((b > 0 && a > INT64_MAX / b) || (b < 0 && b < INT64_MIN / a))) ||
                (a < 0 && ((b > 0 && a < INT64_MIN / b) || (b < 0 && a < INT64_MAX / b)))) {
                mr_estouro(exec, linha, coluna);
            }
            return mr_inteiro(a * b);
    }
    mr_falha(exec, "Invalid operator.");
}

bool mr_iguais(Valor a, Valor b) {
    switch (a.categoria) {
        case INTEIRO: return a.dado.inteiro == b.dado.inteiro;
        case LOGICO: return a.dado.logico == b.dado.logico;
        case TEXTO:
            return a.dado.texto.tamanho == b.dado.texto.tamanho &&
                memcmp(a.dado.texto.dados, b.dado.texto.dados, a.dado.texto.tamanho) == 0;
        default: return false;
    }
}

Valor mr_concatena(Execucao *exec, Valor a, Valor b) {
    Texto esquerda = a.dado.texto;
    Texto direita = b.dado.texto;
    size_t tamanho = mr_soma_tamanhos(exec, esquerda.tamanho, direita.tamanho);
    char *dados = mr_reserva(exec, tamanho == 0 ? 1 : tamanho);
    memcpy(dados, esquerda.dados, esquerda.tamanho);
    memcpy(dados + esquerda.tamanho, direita.dados, direita.tamanho);
    return mr_texto(tamanho, dados);
}

Valor mr_nativa_mapa(Execucao *exec, const Valor *capturas, const Valor *args) {
    (void)capturas;
    Lista lista = args[0].dado.lista;
    Valor *itens = mr_vetor(exec, lista.tamanho);
    for (size_t i = 0; i < lista.tamanho; i++) {
        itens[i] = mr_chama(exec, args[1], &lista.itens[i]);
    }
    return mr_lista(lista.tamanho, itens);
}

Valor mr_nativa_filtra(Execucao *exec, const Valor *capturas, const Valor *args) {
    (void)capturas;
    Lista lista = args[0].dado.lista;
    Valor *itens = mr_vetor(exec, lista.tamanho);
    size_t usados = 0;
    for (size_t i = 0; i < lista.tamanho; i++) {
        if (mr_chama(exec, args[1], &lista.itens[i]).dado.logico) {
            itens[usados++] = lista.itens[i];
        }
    }
    return mr_lista(usados, itens);
}

Valor mr_nativa_dobra(Execucao *exec, const Valor *capturas, const Valor *args) {
    (void)capturas;
    Lista lista = args[0].dado.lista;
    Valor atual = args[1];
    for (size_t i = 0; i < lista.tamanho; i++) {
        atual = mr_chama(exec, args[2], (Valor[]){atual, lista.itens[i]});
    }
    return atual;
}

Valor mr_nativa_junta(Execucao *exec, const Valor *capturas, const Valor *args) {
    (void)capturas;
    Lista lista = args[0].dado.lista;
    Texto separador = args[1].dado.texto;
    size_t tamanho = 0;
    for (size_t i = 0; i < lista.tamanho; i++) {
        if (i != 0) {
            tamanho = mr_soma_tamanhos(exec, tamanho, separador.tamanho);
        }
        tamanho = mr_soma_tamanhos(exec, tamanho, lista.itens[i].dado.texto.tamanho);
    }
    char *dados = mr_reserva(exec, tamanho == 0 ? 1 : tamanho);
    char *cursor = dados;
    for (size_t i = 0; i < lista.tamanho; i++) {
        if (i != 0) {
            memcpy(cursor, separador.dados, separador.tamanho);
            cursor += separador.tamanho;
        }
        Texto texto = lista.itens[i].dado.texto;
        memcpy(cursor, texto.dados, texto.tamanho);
        cursor += texto.tamanho;
    }
    return mr_texto(tamanho, dados);
}

Valor mr_acao(Execucao *exec, Operacao operacao, Valor entrada, Valor proxima) {
    Acao *acao = mr_reserva(exec, sizeof(Acao));
    *acao = (Acao){operacao, entrada, proxima};
    return (Valor){.categoria = ACAO, .dado.acao = acao};
}

Valor mr_nativa_valor(Execucao *exec, const Valor *capturas, const Valor *args) {
    (void)capturas;
    return mr_acao(exec, VALOR, args[0], mr_unidade());
}

Valor mr_nativa_encadeia(Execucao *exec, const Valor *capturas, const Valor *args) {
    (void)capturas;
    return mr_acao(exec, ENCADEIA, args[0], args[1]);
}

Valor mr_nativa_argumentos(Execucao *exec, const Valor *capturas, const Valor *args) {
    (void)capturas;
    (void)args;
    return mr_acao(exec, ARGUMENTOS, mr_unidade(), mr_unidade());
}

Valor mr_nativa_escreva(Execucao *exec, const Valor *capturas, const Valor *args) {
    (void)capturas;
    return mr_acao(exec, ESCREVE, args[0], mr_unidade());
}

Valor mr_argumentos(Execucao *exec) {
    size_t tamanho = exec->argc > 0 ? (size_t)(exec->argc - 1) : 0;
    Valor *itens = mr_vetor(exec, tamanho);
    for (size_t i = 0; i < tamanho; i++) {
        const char *arg = exec->argv[i + 1];
        itens[i] = mr_texto(strlen(arg), arg);
    }
    return mr_lista(tamanho, itens);
}

typedef struct Passo {
    Valor funcao;
    struct Passo *anterior;
} Passo;

void mr_executa(Execucao *exec, Valor atual) {
    Passo *passo = NULL;
    while (atual.categoria == ACAO) {
        const Acao *acao = atual.dado.acao;
        Valor resultado = mr_unidade();
        switch (acao->operacao) {
            case VALOR:
                resultado = acao->entrada;
                break;
            case ARGUMENTOS:
                resultado = mr_argumentos(exec);
                break;
            case ESCREVE: {
                Texto texto = acao->entrada.dado.texto;
                if (fwrite(texto.dados, 1, texto.tamanho, stdout) != texto.tamanho ||
                    fputc('\n', stdout) == EOF || fflush(stdout) == EOF) {
                    mr_falha(exec, "Could not write to standard output.");
                }
                break;
            }
            case ENCADEIA: {
                Passo *novo = mr_reserva(exec, sizeof(Passo));
                *novo = (Passo){acao->proxima, passo};
                passo = novo;
                atual = acao->entrada;
                continue;
            }
        }
        if (passo == NULL) {
            return;
        }
        atual = mr_chama(exec, passo->funcao, &resultado);
        passo = passo->anterior;
    }
}

void mr_programa(Execucao *exec);

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <fcntl.h>
#include <io.h>

int wmain(int argc, wchar_t **argv) {
    Execucao exec = {.argc = argc};
    size_t quantidade = (size_t)argc;
    if (quantidade > SIZE_MAX / sizeof(char *)) {
        mr_falha(&exec, "Too many command-line arguments.");
    }
    exec.argv = mr_reserva(&exec, quantidade == 0 ? 1 : quantidade * sizeof(char *));
    for (int i = 0; i < argc; i++) {
        int tamanho = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, argv[i], -1, NULL, 0, NULL, NULL);
        if (tamanho <= 0) {
            mr_falha(&exec, "Cannot convert a command-line argument to UTF-8.");
        }
        char *arg = mr_reserva(&exec, (size_t)tamanho);
        if (WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, argv[i], -1, arg, tamanho, NULL, NULL) == 0) {
            mr_falha(&exec, "Cannot convert a command-line argument to UTF-8.");
        }
        exec.argv[i] = arg;
    }
    if (_setmode(_fileno(stdout), _O_BINARY) == -1) {
        mr_falha(&exec, "Cannot set binary output mode.");
    }
#else
int main(int argc, char **argv) {
    Execucao exec = {.argc = argc, .argv = argv};
#endif
    mr_programa(&exec);
    mr_libera(&exec);
    return EXIT_SUCCESS;
}
