from .server import server
from .session import cleanup

cleanup()

server.run(transport='stdio')
