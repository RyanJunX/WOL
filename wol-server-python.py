#!/usr/bin/env python3
"""
Wake-on-LAN 服务器 - Python实现
支持WebSocket和HTTP REST API
"""

import asyncio
import websockets
import json
import socket
import struct
import re
from datetime import datetime
from http.server import HTTPServer, BaseHTTPRequestHandler
import threading
from urllib.parse import urlparse, parse_qs
import logging

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# 服务器配置
CONFIG = {
    'websocket_port': 8080,
    'http_port': 3000,
    'magic_packet_port': 9,
    'broadcast_address': '255.255.255.255'
}

class WOLServer:
    def __init__(self):
        self.clients = set()
    
    @staticmethod
    def create_magic_packet(mac_address):
        """创建WOL魔术包"""
        # 清理MAC地址格式
        mac = re.sub(r'[:-]', '', mac_address).lower()
        
        if len(mac) != 12 or not re.match(r'^[0-9a-f]{12}$', mac):
            raise ValueError("无效的MAC地址格式")
        
        # 创建魔术包：6字节0xFF + 16次MAC地址重复
        magic_packet = b'\xFF' * 6
        mac_bytes = bytes.fromhex(mac)
        magic_packet += mac_bytes * 16
        
        return magic_packet
    
    @staticmethod
    def send_wake_on_lan(mac_address, broadcast_addr='255.255.255.255', port=9):
        """发送WOL魔术包"""
        try:
            magic_packet = WOLServer.create_magic_packet(mac_address)
            
            # 创建UDP socket
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            
            # 发送魔术包
            sock.sendto(magic_packet, (broadcast_addr, port))
            sock.close()
            
            logger.info(f"✅ WOL魔术包已发送: {mac_address} -> {broadcast_addr}:{port}")
            
            return {
                'success': True,
                'message': 'WOL包发送成功',
                'mac': mac_address,
                'target': broadcast_addr,
                'port': port,
                'timestamp': datetime.now().isoformat()
            }
            
        except Exception as e:
            logger.error(f"❌ WOL发送失败: {str(e)}")
            raise e
    
    @staticmethod
    def check_device_status(ip_address, timeout=3):
        """检查设备在线状态"""
        common_ports = [22, 80, 135, 139, 443, 445, 3389, 5900]
        is_online = False
        
        for port in common_ports:
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(timeout / len(common_ports))
                result = sock.connect_ex((ip_address, port))
                sock.close()
                
                if result == 0:
                    is_online = True
                    break
                    
            except Exception:
                continue
        
        return {
            'online': is_online,
            'ip': ip_address,
            'timestamp': datetime.now().isoformat()
        }
    
    async def handle_websocket_client(self, websocket, path):
        """处理WebSocket客户端连接"""
        client_addr = websocket.remote_address
        self.clients.add(websocket)
        logger.info(f"🔗 WebSocket客户端连接: {client_addr}")
        
        # 发送欢迎消息
        welcome_msg = {
            'type': 'welcome',
            'message': 'WOL服务器连接成功',
            'server': 'Python WOL Server v1.0',
            'timestamp': datetime.now().isoformat()
        }
        await websocket.send(json.dumps(welcome_msg))
        
        try:
            async for message in websocket:
                try:
                    data = json.loads(message)
                    logger.info(f"📨 收到命令: {data.get('action')} 从 {client_addr}")
                    
                    response = await self.process_command(data)
                    await websocket.send(json.dumps(response))
                    
                except json.JSONDecodeError:
                    error_response = {
                        'success': False,
                        'error': '无效的JSON格式',
                        'timestamp': datetime.now().isoformat()
                    }
                    await websocket.send(json.dumps(error_response))
                    
                except Exception as e:
                    error_response = {
                        'success': False,
                        'error': str(e),
                        'timestamp': datetime.now().isoformat()
                    }
                    await websocket.send(json.dumps(error_response))
                    
        except websockets.exceptions.ConnectionClosed:
            pass
        finally:
            self.clients.discard(websocket)
            logger.info(f"🔌 WebSocket客户端断开: {client_addr}")
    
    async def process_command(self, data):
        """处理客户端命令"""
        action = data.get('action')
        
        if action == 'wake':
            mac = data.get('mac')
            broadcast = data.get('broadcast', CONFIG['broadcast_address'])
            port = data.get('port', CONFIG['magic_packet_port'])
            
            if not mac:
                raise ValueError('MAC地址参数缺失')
            
            return self.send_wake_on_lan(mac, broadcast, port)
            
        elif action == 'status':
            ip = data.get('ip')
            if not ip:
                raise ValueError('IP地址参数缺失')
            
            return self.check_device_status(ip)
            
        elif action == 'ping':
            return {
                'type': 'pong',
                'timestamp': datetime.now().isoformat()
            }
            
        else:
            raise ValueError(f'未知命令: {action}')

class HTTPRequestHandler(BaseHTTPRequestHandler):
    """HTTP请求处理器"""
    
    def do_OPTIONS(self):
        """处理CORS预检请求"""
        self.send_cors_headers()
        self.end_headers()
    
    def do_GET(self):
        """处理GET请求"""
        self.send_cors_headers()
        
        parsed_url = urlparse(self.path)
        path = parsed_url.path
        query_params = parse_qs(parsed_url.query)
        
        try:
            if path == '/' or path == '/health':
                # 健康检查端点
                response = {
                    'service': 'Wake-on-LAN Server',
                    'version': '1.0.0',
                    'status': 'running',
                    'endpoints': {
                        'websocket': f'ws://localhost:{CONFIG["websocket_port"]}',
                        'rest_api': f'http://localhost:{CONFIG["http_port"]}/api/wol',
                        'status_check': f'http://localhost:{CONFIG["http_port"]}/api/status?ip=<target_ip>'
                    },
                    'timestamp': datetime.now().isoformat()
                }
                self.send_json_response(200, response)
                
            elif path == '/api/status':
                # 状态检查
                ip = query_params.get('ip', [None])[0]
                if not ip:
                    self.send_json_response(400, {
                        'success': False,
                        'error': 'IP地址参数缺失'
                    })
                    return
                
                result = WOLServer.check_device_status(ip)
                self.send_json_response(200, result)
                
            elif path == '/api/wol':
                # GET方式发送WOL
                mac = query_params.get('mac', [None])[0]
                if not mac:
                    self.send_json_response(400, {
                        'success': False,
                        'error': 'MAC地址参数缺失'
                    })
                    return
                
                broadcast = query_params.get('broadcast', [CONFIG['broadcast_address']])[0]
                port = int(query_params.get('port', [CONFIG['magic_packet_port']])[0])
                
                result = WOLServer.send_wake_on_lan(mac, broadcast, port)
                self.send_json_response(200, result)
                logger.info(f"✅ REST API WOL (GET): {mac}")
                
            else:
                self.send_json_response(404, {
                    'success': False,
                    'error': '端点未找到',
                    'available_endpoints': ['/api/wol', '/api/status', '/health']
                })
                
        except Exception as e:
            logger.error(f"❌ GET请求处理错误: {str(e)}")
            self.send_json_response(500, {
                'success': False,
                'error': '服务器内部错误'
            })
    
    def do_POST(self):
        """处理POST请求"""
        self.send_cors_headers()
        
        parsed_url = urlparse(self.path)
        path = parsed_url.path
        
        try:
            if path == '/api/wol':
                # POST方式发送WOL
                content_length = int(self.headers['Content-Length'])
                post_data = self.rfile.read(content_length)
                data = json.loads(post_data.decode('utf-8'))
                
                mac = data.get('mac')
                if not mac:
                    self.send_json_response(400, {
                        'success': False,
                        'error': 'MAC地址参数缺失'
                    })
                    return
                
                broadcast = data.get('broadcast', CONFIG['broadcast_address'])
                port = data.get('port', CONFIG['magic_packet_port'])
                
                result = WOLServer.send_wake_on_lan(mac, broadcast, port)
                self.send_json_response(200, result)
                logger.info(f"✅ REST API WOL (POST): {mac}")
                
            else:
                self.send_json_response(404, {
                    'success': False,
                    'error': '端点未找到'
                })
                
        except json.JSONDecodeError:
            self.send_json_response(400, {
                'success': False,
                'error': '无效的JSON格式'
            })
        except Exception as e:
            logger.error(f"❌ POST请求处理错误: {str(e)}")
            self.send_json_response(500, {
                'success': False,
                'error': '服务器内部错误'
            })
    
    def send_cors_headers(self):
        """发送CORS头"""
        self.send_response(200)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type, Authorization')
        self.send_header('Content-Type', 'application/json')
    
    def send_json_response(self, status_code, data):
        """发送JSON响应"""
        self.send_response(status_code)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps(data, indent=2, ensure_ascii=False).encode('utf-8'))
    
    def log_message(self, format, *args):
        """重写日志方法以使用标准日志格式"""
        logger.info(f"HTTP {format % args}")

def start_http_server():
    """启动HTTP服务器"""
    server = HTTPServer(('localhost', CONFIG['http_port']), HTTPRequestHandler)
    logger.info(f"🌐 HTTP REST API 服务器启动: http://localhost:{CONFIG['http_port']}")
    server.serve_forever()

async def start_websocket_server():
    """启动WebSocket服务器"""
    wol_server = WOLServer()
    logger.info(f"🔌 WebSocket 服务器启动: ws://localhost:{CONFIG['websocket_port']}")
    
    async with websockets.serve(
        wol_server.handle_websocket_client,
        'localhost',
        CONFIG['websocket_port']
    ):
        await asyncio.Future()  # 运行直到被取消

def main():
    """主函数"""
    print("🚀 启动 Wake-on-LAN 服务器...")
    print("")
    
    # 启动HTTP服务器（在单独线程中）
    http_thread = threading.Thread(target=start_http_server, daemon=True)
    http_thread.start()
    
    # 打印使用信息
    print("📋 可用端点:")
    print(f"   GET  /health                    - 服务器状态")
    print(f"   POST /api/wol                   - 发送WOL (JSON)")
    print(f"   GET  /api/wol?mac=XX:XX:XX:XX   - 发送WOL (查询参数)")
    print(f"   GET  /api/status?ip=192.168.1.x - 检查设备状态")
    print("")
    print("💡 使用示例:")
    print(f"   curl -X POST http://localhost:{CONFIG['http_port']}/api/wol \\")
    print("        -H \"Content-Type: application/json\" \\")
    print("        -d '{\"mac\": \"FC:34:97:DD:5D:F5\"}'")
    print("")
    print("✅ 服务器运行中，等待客户端连接...")
    print("按 Ctrl+C 退出")
    
    # 启动WebSocket服务器（主事件循环）
    try:
        asyncio.run(start_websocket_server())
    except KeyboardInterrupt:
        print("\n🛑 收到关闭信号，正在关闭服务器...")
        print("✅ 服务器已关闭")

if __name__ == "__main__":
    main()