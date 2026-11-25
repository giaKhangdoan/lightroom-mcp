"""MCP image visibility probe; stdout is reserved for the protocol."""
from io import BytesIO
from PIL import Image as PILImage
from mcp.server.mcpserver import MCPServer, Image

server = MCPServer('style-match-image-probe')

@server.tool()
def split_image() -> Image:
    """Return a red-left, blue-right JPEG."""
    picture = PILImage.new('RGB', (256, 128), 'red')
    picture.paste((0, 0, 255), (128, 0, 256, 128))
    buf = BytesIO()
    picture.save(buf, format='JPEG', quality=90)
    return Image(data=buf.getvalue(), format='jpeg')

if __name__ == '__main__':
    server.run(transport='stdio')
