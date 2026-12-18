"""Conexoes seguras (HTTPS) que funcionam tambem com antivirus e redes de empresa.

O Python usa a propria lista de certificados (``certifi``), nao a do Windows. Antivirus com
"verificacao de HTTPS" (Kaspersky, Avast, ESET...) e redes de empresa colocam um certificado
proprio no meio da conexao, instalado so no Windows. Resultado: o navegador funciona, mas o
Jarvis recebia ``CERTIFICATE_VERIFY_FAILED: self-signed certificate in certificate chain`` e a
voz da ElevenLabs caia para a do Google.

Com o ``truststore``, o Jarvis confere os certificados pelo proprio sistema (como o navegador e o
``pip``). A verificacao continua ligada: so a lista de quem e confiavel passa a ser a do Windows.
"""

from __future__ import annotations

import logging
import ssl
from functools import lru_cache

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def contexto_ssl() -> ssl.SSLContext | bool:
    """Contexto SSL que usa os certificados do sistema; ``True`` (padrao do httpx) se nao der.

    Returns:
        Um ``ssl.SSLContext`` do truststore, ou ``True`` para o httpx usar a verificacao padrao.
        Nunca devolve ``False``: a verificacao de certificado nunca e desligada.
    """
    try:
        import truststore

        contexto = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception as erro:  # noqa: BLE001 - sem truststore: segue com o padrao do httpx
        logger.info("certificados do sistema indisponiveis (%s); uso os do Python", erro)
        return True
    return contexto
