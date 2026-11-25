import asyncio
import sys
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

async def main():
    params = StdioServerParameters(command=sys.executable, args=[str(Path(__file__).with_name('mcp_image_probe.py'))])
    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            result = await session.call_tool('split_image', {})
            assert any(block.type == 'image' and block.mime_type == 'image/jpeg' for block in result.content), result
    print('MCP image/jpeg content: OK')

if __name__ == '__main__':
    asyncio.run(main())
