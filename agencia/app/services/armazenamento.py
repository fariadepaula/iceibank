"""Estado durável da agência: contas (com reservas), coordenações e
participações do 2PC, num único arquivo por agência. Uma mudança de saldo e a
mudança do estado da transação que a causou são gravadas juntas, ou nenhuma."""

import json
import os
import threading

from app import config


class EstadoDuravel:
    def __init__(self, id_agencia: int):
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.caminho = config.DATA_DIR / f"estado-agencia-{id_agencia}.json"
        self.contas: dict[int, dict] = {}
        self.coordenacoes: dict[str, dict] = {}
        self.participacoes: dict[str, dict] = {}
        self.operacoes_vistas: dict[str, dict] = {}
        # Saga (funcionalidade adicional): as sagas que esta agência orquestra e
        # o resultado de cada passo que ela executou como participante
        self.sagas: dict[str, dict] = {}
        self.passos_saga: dict[str, dict] = {}
        # Único lock da agência: rotas HTTP (pool de threads), a reentrega do
        # coordenador e a resolução de dúvida do participante mexem no mesmo
        # estado. Reentrante porque salvar() é chamado com ele já adquirido.
        self.lock = threading.RLock()
        self._carregar()

    def _carregar(self) -> None:
        if not self.caminho.exists():
            return
        dados = json.loads(self.caminho.read_text(encoding="utf-8"))
        # JSON só tem chaves string; os ids de conta voltam a ser int
        self.contas = {int(k): v for k, v in dados.get("contas", {}).items()}
        self.coordenacoes = dados.get("coordenacoes", {})
        self.participacoes = dados.get("participacoes", {})
        self.operacoes_vistas = dados.get("operacoesVistas", {})
        self.sagas = dados.get("sagas", {})
        self.passos_saga = dados.get("passosSaga", {})

    def salvar(self) -> None:
        """Escrita atômica: temporário, fsync e só então rename. Se a agência cair
        no meio, sobra o arquivo antigo inteiro (ou um .tmp ignorado), nunca um
        arquivo pela metade."""
        with self.lock:
            dados = {
                "contas": self.contas,
                "coordenacoes": self.coordenacoes,
                "participacoes": self.participacoes,
                "operacoesVistas": self.operacoes_vistas,
                "sagas": self.sagas,
                "passosSaga": self.passos_saga,
            }
            temporario = self.caminho.with_suffix(".json.tmp")
            with open(temporario, "w", encoding="utf-8") as arquivo:
                json.dump(dados, arquivo, ensure_ascii=False)
                arquivo.flush()
                os.fsync(arquivo.fileno())
            os.replace(temporario, self.caminho)  # atômico no mesmo sistema de arquivos


def saldo_disponivel(conta: dict) -> float:
    """O que pode ser gasto agora: saldo menos o que está reservado por
    transações 2PC que ainda não terminaram."""
    return conta["saldo"] - conta.get("reservado", 0)
