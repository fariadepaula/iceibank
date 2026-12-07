import threading
import time

import requests

from app import config
from app.services import interno

TIMEOUT_S = 1  # mesmo valor do roteiro (TIMEOUT_MS = 1000)


class ServicoBully:
    """Eleição de líder pelo algoritmo de Bully: vence a agência ativa de maior ID."""

    def __init__(self, id_agencia: int, relogio, registro):
        self.id_agencia = id_agencia
        self.relogio = relogio
        self.registro = registro
        self._lider_atual = None
        self._eleicao_em_andamento = False
        # Rotas HTTP (pool de threads do FastAPI) e o heartbeat mexem no mesmo estado
        self._lock = threading.Lock()

    def _agencias_com_id_maior(self):
        return [a for a in config.AGENCIAS if a["id"] > self.id_agencia]

    def iniciar_eleicao(self) -> None:
        with self._lock:
            if self._eleicao_em_andamento:
                return
            self._eleicao_em_andamento = True
        try:
            vetor = self.relogio.evento_local()
            self.registro.registrar("ELEICAO_INICIADA", vetor, {"idAgencia": self.id_agencia})

            alguem_respondeu = False
            for agencia in self._agencias_com_id_maior():
                try:
                    vetor_envio = self.relogio.ao_enviar()
                    resposta = interno.post(
                        f"{agencia['url']}/bully/eleicao",
                        {"origemId": self.id_agencia, "vetorEnvio": vetor_envio},
                        timeout=TIMEOUT_S,
                    )
                    resposta.raise_for_status()
                    alguem_respondeu = True
                except requests.exceptions.RequestException:
                    pass  # agência fora do ar ou não respondeu a tempo
        finally:
            with self._lock:
                self._eleicao_em_andamento = False

        if not alguem_respondeu:
            self._tornar_me_lider()
        # Se alguém maior respondeu, é ela quem conduz a própria eleição e
        # anuncia o resultado via /bully/coordenador.

    def _tornar_me_lider(self) -> None:
        with self._lock:
            self._lider_atual = self.id_agencia
        vetor = self.relogio.evento_local()
        self.registro.registrar("TORNOU_LIDER", vetor, {"idAgencia": self.id_agencia})

        for agencia in config.AGENCIAS:
            if agencia["id"] == self.id_agencia:
                continue
            try:
                vetor_envio = self.relogio.ao_enviar()
                interno.post(
                    f"{agencia['url']}/bully/coordenador",
                    {"liderId": self.id_agencia, "vetorEnvio": vetor_envio},
                    timeout=TIMEOUT_S,
                )
            except requests.exceptions.RequestException:
                pass  # fora do ar: descobre a líder quando voltar e fizer a própria eleição

    def receber_eleicao(self, origem_id: int, vetor_recebido: list[int]) -> None:
        vetor = self.relogio.ao_receber(vetor_recebido)
        self.registro.registrar("ELEICAO_RECEBIDA", vetor, {"de": origem_id, "minhaId": self.id_agencia})
        # O 200 da rota é o "OK" implícito. A eleição própria roda em outra thread
        # para a resposta sair antes do timeout de 1s de quem perguntou.
        threading.Thread(target=self.iniciar_eleicao, daemon=True).start()

    def receber_coordenador(self, lider_id: int, vetor_recebido: list[int]) -> None:
        vetor = self.relogio.ao_receber(vetor_recebido)
        # Regra do Bully: uma líder com id MENOR que o meu não vale. Acontece
        # quando uma agência sobe antes das outras e se autoproclama líder, e o
        # anúncio chega depois de eu já ter assumido. Em vez de aceitar, disputo.
        if lider_id < self.id_agencia:
            self.registro.registrar("LIDER_MENOR_REJEITADO", vetor, {"liderId": lider_id, "agencia": self.id_agencia})
            threading.Thread(target=self.iniciar_eleicao, daemon=True).start()
            return
        with self._lock:
            self._lider_atual = lider_id
        self.registro.registrar("LIDER_ANUNCIADO", vetor, {"liderId": lider_id, "agencia": self.id_agencia})

    def obter_lider_atual(self):
        with self._lock:
            return self._lider_atual

    def verificar_lider(self) -> None:
        lider = self.obter_lider_atual()
        if lider is None:
            self.iniciar_eleicao()
            return
        if lider == self.id_agencia:
            # Uma líder também pode estar errada: se ela se declarou durante uma
            # falha de rede, as agências de ID maior continuam no ar e se acham
            # líderes também (no teste do Sprint 4, as 3 ficaram assim por mais
            # de um minuto). Se alguma de ID maior responde, a eleição devolve
            # a liderança a ela.
            for agencia in self._agencias_com_id_maior():
                try:
                    requests.get(f"{agencia['url']}/bully/lider", timeout=TIMEOUT_S).raise_for_status()
                except requests.exceptions.RequestException:
                    continue
                self.registro.registrar("LIDER_MAIOR_DETECTADA", self.relogio.evento_local(), {"maior": agencia["id"], "agencia": self.id_agencia})
                self.iniciar_eleicao()
                return
            return

        lider_info = next(a for a in config.AGENCIAS if a["id"] == lider)
        try:
            requests.get(f"{lider_info['url']}/bully/lider", timeout=TIMEOUT_S).raise_for_status()
        except requests.exceptions.RequestException:
            vetor = self.relogio.evento_local()
            self.registro.registrar("LIDER_NAO_RESPONDEU", vetor, {"liderAtual": lider, "agencia": self.id_agencia})
            with self._lock:
                # Só esquece se ninguém anunciou outra líder enquanto o GET esperava
                if self._lider_atual == lider:
                    self._lider_atual = None
            self.iniciar_eleicao()

    def iniciar_heartbeat(self, intervalo_s: float = 3) -> None:
        def laco():
            while True:
                time.sleep(intervalo_s)
                try:
                    self.verificar_lider()
                except Exception as erro:  # o heartbeat não pode morrer por um erro pontual
                    print(f"[bully] erro no heartbeat: {erro!r}")

        threading.Thread(target=laco, name="heartbeat-bully", daemon=True).start()
