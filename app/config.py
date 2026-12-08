"""Constantes et valeurs par défaut pour l'automatisation Dorado V6."""

# Adresses de management par défaut à la sortie d'usine (configuration Huawei Dorado)
DEFAULT_MGMT_IP_CTRL_A = "192.168.128.101"
DEFAULT_MGMT_IP_CTRL_B = "192.168.128.102"
DEFAULT_MGMT_NETMASK = "255.255.0.0"  # /16

DEFAULT_USER = "admin"

# Port API DeviceManager (REST HTTPS)
API_PORT = 8088

# Serveur Quorum (conteneur Docker qsadmin) - cf hypermetro.md
QUORUM_CERT_TYPE_HYPERMETRO = 3
