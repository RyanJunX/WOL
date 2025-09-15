// wol-server.js - Wake-on-LAN WebSocket服务器
const WebSocket = require('ws');
const dgram = require('dgram');
const net = require('net');
const http = require('http');
const url = require('url');

// 配置
const CONFIG = {
    websocketPort: 8080,
    httpPort: 3000,
    allowedOrigins: ['*'], // 生产环境中应该限制具体域名
    magicPacketPort: 9,
    broadcastAddress: '255.255.255.255'
};

console.log('🚀 启动 Wake-on-LAN 服务器...');

// 创建魔术包函数
function createMagicPacket(macAddress) {
    const mac = macAddress.replace(/[:-]/g, '').toLowerCase();
    
    if (mac.length !== 12 || !/^[0-9a-f]{12}$/.test(mac)) {
        throw new Error('无效的MAC地址格式');
    }
    
    // 魔术包 = 6字节0xFF + 16次MAC地址重复
    const magicPacket = Buffer.alloc(102);
    
    // 填充前6个字节为0xFF
    for (let i = 0; i < 6; i++) {
        magicPacket[i] = 0xFF;
    }
    
    // 重复MAC地址16次
    const macBuffer = Buffer.from(mac, 'hex');
    for (let i = 0; i < 16; i++) {
        macBuffer.copy(magicPacket, 6 + i * 6);
    }
    
    return magicPacket;
}

// 发送WOL包函数
function sendWakeOnLAN(macAddress, broadcastAddress = CONFIG.broadcastAddress, port = CONFIG.magicPacketPort) {
    return new Promise((resolve, reject) => {
        try {
            const magicPacket = createMagicPacket(macAddress);
            const client = dgram.createSocket('udp4');
            
            client.bind(function() {
                client.setBroadcast(true);
            });
            
            client.send(magicPacket, 0, magicPacket.length, port, broadcastAddress, function(error) {
                if (error) {
                    console.error('❌ WOL发送失败:', error.message);
                    reject(error);
                } else {
                    console.log(`✅ WOL魔术包已发送: ${macAddress} -> ${broadcastAddress}:${port}`);
                    resolve({
                        success: true,
                        message: 'WOL包发送成功',
                        mac: macAddress,
                        target: broadcastAddress,
                        port: port,
                        timestamp: new Date().toISOString()
                    });
                }
                client.close();
            });
            
        } catch (error) {
            console.error('❌ 创建魔术包失败:', error.message);
            reject(error);
        }
    });
}

// 检查设备在线状态
function checkDeviceStatus(ipAddress, timeout = 3000) {
    return new Promise((resolve) => {
        const commonPorts = [22, 80, 135, 139, 443, 445, 3389, 5900];
        let checkedPorts = 0;
        let isOnline = false;
        
        const checkComplete = () => {
            resolve({
                online: isOnline,
                ip: ipAddress,
                timestamp: new Date().toISOString()
            });
        };
        
        commonPorts.forEach(port => {
            const socket = new net.Socket();
            
            socket.setTimeout(timeout / commonPorts.length);
            
            socket.on('connect', function() {
                isOnline = true;
                socket.destroy();
                checkComplete();
            });
            
            socket.on('timeout', function() {
                socket.destroy();
                checkedPorts++;
                if (checkedPorts === commonPorts.length && !isOnline) {
                    checkComplete();
                }
            });
            
            socket.on('error', function() {
                checkedPorts++;
                if (checkedPorts === commonPorts.length && !isOnline) {
                    checkComplete();
                }
            });
            
            socket.connect(port, ipAddress);
        });
    });
}

// WebSocket服务器
const wss = new WebSocket.Server({ 
    port: CONFIG.websocketPort,
    verifyClient: (info) => {
        // 简单的CORS检查
        const origin = info.origin;
        return CONFIG.allowedOrigins.includes('*') || CONFIG.allowedOrigins.includes(origin);
    }
});

wss.on('connection', function connection(ws, request) {
    const clientIP = request.socket.remoteAddress;
    console.log(`🔗 WebSocket客户端连接: ${clientIP}`);
    
    // 发送欢迎消息
    ws.send(JSON.stringify({
        type: 'welcome',
        message: 'WOL服务器连接成功',
        server: 'Node.js WOL Server v1.0',
        timestamp: new Date().toISOString()
    }));
    
    ws.on('message', async function incoming(message) {
        try {
            const data = JSON.parse(message);
            console.log(`📨 收到命令: ${data.action} 从 ${clientIP}`);
            
            let response;
            
            switch (data.action) {
                case 'wake':
                    response = await sendWakeOnLAN(data.mac, data.broadcast, data.port);
                    break;
                    
                case 'status':
                    response = await checkDeviceStatus(data.ip);
                    break;
                    
                case 'ping':
                    response = {
                        type: 'pong',
                        timestamp: new Date().toISOString()
                    };
                    break;
                    
                default:
                    response = {
                        success: false,
                        error: `未知命令: ${data.action}`
                    };
            }
            
            ws.send(JSON.stringify(response));
            
        } catch (error) {
            console.error('❌ 处理消息错误:', error.message);
            ws.send(JSON.stringify({
                success: false,
                error: error.message,
                timestamp: new Date().toISOString()
            }));
        }
    });
    
    ws.on('close', function close() {
        console.log(`🔌 WebSocket客户端断开: ${clientIP}`);
    });
    
    ws.on('error', function error(err) {
        console.error('❌ WebSocket错误:', err.message);
    });
});

// HTTP REST API服务器
const server = http.createServer(async (req, res) => {
    // CORS处理
    res.setHeader('Access-Control-Allow-Origin', '*');
    res.setHeader('Access-Control-Allow-Methods', 'GET, POST, OPTIONS');
    res.setHeader('Access-Control-Allow-Headers', 'Content-Type, Authorization');
    
    if (req.method === 'OPTIONS') {
        res.writeHead(200);
        res.end();
        return;
    }
    
    const parsedUrl = url.parse(req.url, true);
    const pathname = parsedUrl.pathname;
    
    try {
        let responseData;
        
        if (pathname === '/api/wol' && req.method === 'POST') {
            // POST WOL请求
            let body = '';
            req.on('data', chunk => body += chunk.toString());
            req.on('end', async () => {
                try {
                    const data = JSON.parse(body);
                    responseData = await sendWakeOnLAN(data.mac, data.broadcast, data.port);
                    
                    res.writeHead(200, {'Content-Type': 'application/json'});
                    res.end(JSON.stringify(responseData));
                    
                    console.log(`✅ REST API WOL: ${data.mac}`);
                } catch (error) {
                    res.writeHead(400, {'Content-Type': 'application/json'});
                    res.end(JSON.stringify({
                        success: false,
                        error: error.message
                    }));
                }
            });
            
        } else if (pathname === '/api/status' && req.method === 'GET') {
            // GET状态检查
            const ip = parsedUrl.query.ip;
            if (!ip) {
                res.writeHead(400, {'Content-Type': 'application/json'});
                res.end(JSON.stringify({
                    success: false,
                    error: 'IP地址参数缺失'
                }));
                return;
            }
            
            responseData = await checkDeviceStatus(ip);
            res.writeHead(200, {'Content-Type': 'application/json'});
            res.end(JSON.stringify(responseData));
            
        } else if (pathname === '/api/wol' && req.method === 'GET') {
            // GET WOL请求（通过查询参数）
            const mac = parsedUrl.query.mac;
            const broadcast = parsedUrl.query.broadcast || CONFIG.broadcastAddress;
            const port = parseInt(parsedUrl.query.port) || CONFIG.magicPacketPort;
            
            if (!mac) {
                res.writeHead(400, {'Content-Type': 'application/json'});
                res.end(JSON.stringify({
                    success: false,
                    error: 'MAC地址参数缺失'
                }));
                return;
            }
            
            responseData = await sendWakeOnLAN(mac, broadcast, port);
            res.writeHead(200, {'Content-Type': 'application/json'});
            res.end(JSON.stringify(responseData));
            
        } else if (pathname === '/' || pathname === '/health') {
            // 健康检查端点
            responseData = {
                service: 'Wake-on-LAN Server',
                version: '1.0.0',
                status: 'running',
                endpoints: {
                    websocket: `ws://localhost:${CONFIG.websocketPort}`,
                    rest_api: `http://localhost:${CONFIG.httpPort}/api/wol`,
                    status_check: `http://localhost:${CONFIG.httpPort}/api/status?ip=<target_ip>`
                },
                timestamp: new Date().toISOString()
            };
            
            res.writeHead(200, {'Content-Type': 'application/json'});
            res.end(JSON.stringify(responseData, null, 2));
            
        } else {
            res.writeHead(404, {'Content-Type': 'application/json'});
            res.end(JSON.stringify({
                success: false,
                error: '端点未找到',
                available_endpoints: ['/api/wol', '/api/status', '/health']
            }));
        }
        
    } catch (error) {
        console.error('❌ HTTP请求处理错误:', error.message);
        res.writeHead(500, {'Content-Type': 'application/json'});
        res.end(JSON.stringify({
            success: false,
            error: '服务器内部错误'
        }));
    }
});

server.listen(CONFIG.httpPort, () => {
    console.log(`🌐 HTTP REST API 服务器启动: http://localhost:${CONFIG.httpPort}`);
    console.log(`🔌 WebSocket 服务器启动: ws://localhost:${CONFIG.websocketPort}`);
    console.log('');
    console.log('📋 可用端点:');
    console.log(`   GET  /health                    - 服务器状态`);
    console.log(`   POST /api/wol                   - 发送WOL (JSON)`);
    console.log(`   GET  /api/wol?mac=XX:XX:XX:XX   - 发送WOL (查询参数)`);
    console.log(`   GET  /api/status?ip=192.168.1.x - 检查设备状态`);
    console.log('');
    console.log('💡 使用示例:');
    console.log(`   curl -X POST http://localhost:${CONFIG.httpPort}/api/wol \\`);
    console.log(`        -H "Content-Type: application/json" \\`);
    console.log(`        -d '{"mac": "FC:34:97:DD:5D:F5"}'`);
    console.log('');
    console.log('✅ 服务器运行中，等待客户端连接...');
});

// 优雅关闭处理
process.on('SIGINT', () => {
    console.log('\n🛑 收到关闭信号，正在关闭服务器...');
    
    wss.close(() => {
        console.log('✅ WebSocket服务器已关闭');
    });
    
    server.close(() => {
        console.log('✅ HTTP服务器已关闭');
        process.exit(0);
    });
});

// 全局错误处理
process.on('uncaughtException', (error) => {
    console.error('❌ 未捕获的异常:', error);
});

process.on('unhandledRejection', (reason, promise) => {
    console.error('❌ 未处理的Promise拒绝:', reason);
});

// 导出模块（如果需要在其他文件中使用）
module.exports = {
    sendWakeOnLAN,
    checkDeviceStatus,
    createMagicPacket
};