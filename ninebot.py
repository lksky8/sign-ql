"""
九号出行签到脚本

作者：https://github.com/lksky8/sign-ql
最后更新日期：2026-12-23
食用方法：用抓包软件(如Fiddler、Charles、Reqable等)打开九号出行app抓请求url=https://cn-cbu-gateway.ninebot.com/portal/api/user-sign/v2，在请求头中找到Authorization字段，device_token需要找其他请求头里面的device_id字段
支持多用户运行
多用户用&或者@隔开
nb_token格式：账号1#device_token#Authorization
则填写环境变量为
export nb_token="账号1#C5A59624-6666-4682-9876-F8184F3D2CF0#eyJhbGciOiJIUzI1NiJ9....&账号2#C5A59624-5555-1234-9E41-F8184F3D2CF0#eyJhbGciOiJIUzI1NiJ9...."

cron: 12 3 * * *
"""

import requests
import time
import base64, struct, hmac, hashlib, json, secrets
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
import random, string, os, re

# 推送开关
isPush = True

send_msg = ''
one_msg = ''

def Log(cont=''):
    global send_msg, one_msg
    if cont:
        one_msg += f'\n{cont}'
        send_msg += f'\n{cont}'

def send_notification_message(title):
    try:
        from notify import send
        print("加载通知服务成功！")
        send(title, send_msg)
    except Exception as e:
        if e:
            print('发送通知消息失败！')

class NineBot:
    def __init__(self, name, device_token, Authorization: str):
        self.name = name
        self.token = Authorization
        self.device_token = device_token
        self.hostname = b"h5-bj.ninebot.com"
        self.hmac_key = b"6223762ba2794fe3afc1dfce2d1d6de6uiyugdazbdz"
        self.UP_KEY = bytes.fromhex("5a93a959ac56753ba47fadc4a6d4e857")
        self.DN_KEY = bytes.fromhex("1c024d66cb0509b32f58657d1e45b588")

    def request(self, method, url, max_retries=5, **kwargs):
        for attempt in range(1, max_retries + 1):
            try:
                response = requests.request(method, url, timeout=15, **kwargs)
                if response.status_code < 500:
                    return response
                print(f'[{self.name}] 请求返回 HTTP {response.status_code}，第 {attempt}/{max_retries} 次重试')
            except requests.exceptions.RequestException as e:
                print(f'[{self.name}] 请求异常：{e}，第 {attempt}/{max_retries} 次重试')
            if attempt < max_retries:
                time.sleep(2)
        print(f'[{self.name}] 请求重试 {max_retries} 次后仍失败')
        return None

    def encrypt(self, json_bytes, ts_ms, counter=1):
        token = "".join(random.choices(string.ascii_letters + string.digits, k=16)).encode()
        nonce = secrets.token_bytes(16)
        pt = struct.pack("<qH", ts_ms, len(self.hostname)) + self.hostname
        pt += struct.pack("<HIIIIHH", 0, 0, counter, 0, 0, 0, len(nonce)) + nonce
        pt += struct.pack("<II", 0, len(json_bytes)) + json_bytes
        pad = 16 - len(pt) % 16
        pt += bytes([pad]) * pad
        iv = hmac.new(self.hmac_key, token, hashlib.md5).digest()
        e = Cipher(algorithms.AES(self.UP_KEY), modes.CBC(iv)).encryptor()
        ct = e.update(pt) + e.finalize()
        head = struct.pack("<III", 41 + len(ct), 1, 0) + struct.pack("<I", 32)
        head += b"\x03" + struct.pack("<i", 101) + token
        head += struct.pack("<i", len(ct)) + ct
        pkt = head + hmac.new(self.hmac_key, head, hashlib.md5).digest()
        return base64.urlsafe_b64encode(pkt).rstrip(b"=").decode()

    def decrypt_request(self,a_b64: str) -> dict:
        b = base64.urlsafe_b64decode(a_b64 + "=" * (-len(a_b64) % 4))
        ctlen = struct.unpack_from("<i", b, 37)[0]
        c = ctlen + 41
        assert hmac.new(self.hmac_key, b[:c], hashlib.md5).digest() == b[c:c + 16], "HMAC 校验失败"
        token = b[21:37]
        print(f"token: {token.decode()}")
        iv = hmac.new(self.hmac_key, token, hashlib.md5).digest()
        d = Cipher(algorithms.AES(self.UP_KEY), modes.CBC(iv)).decryptor()
        pt = d.update(b[41:41 + ctlen]) + d.finalize()
        pt = pt[:-pt[-1]]
        ts, hlen = struct.unpack_from("<qH", pt, 0)
        host = pt[10:10 + hlen]
        off = 10 + hlen
        _, _, counter, _, _, _, nlen = struct.unpack_from("<HIIIIHH", pt, off)
        off += 22
        nonce = pt[off:off + nlen]
        off += nlen
        extra, mlen = struct.unpack_from("<II", pt, off)
        off += 8
        msg = pt[off:off + mlen]
        return {"ts": ts, "host": host.decode(), "counter": counter, "nonce": nonce.decode(), "extra": extra, "body": json.loads(msg)}

    def decrypt_response(self, a_b64: str) -> dict:
        b = base64.b64decode(a_b64)
        ctlen = struct.unpack_from("<i", b, 30)[0]
        c = ctlen + 38
        assert hmac.new(self.hmac_key, b[:c], hashlib.md5).digest() == b[c:c + 16], "HMAC 校验失败"
        iv = hmac.new(self.hmac_key, b[14:30], hashlib.md5).digest()
        d = Cipher(algorithms.AES(self.DN_KEY), modes.CBC(iv)).decryptor()
        pt = d.update(b[34:34 + ctlen]) + d.finalize()
        pt = pt[:-pt[-1]]
        return json.loads(pt)

    def sign_new(self):
        # 新版签到
        body = json.dumps({'deviceId': self.device_token}, separators=(",", ":"), ensure_ascii=False)

        json_data = {
            "a": self.encrypt(body.encode(), int(time.time() * 1000))
        }

        headers = {
            'User-Agent': "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 Segway v6 C 610143873",
            'Accept': "application/json, text/plain, */*",
            'Content-Type': "application/json",
            'Referer': "https://h5-bj.ninebot.com/",
            'Language': "zh",
            'X-App-Id': "2e702907-214d-4fd8-94df-4bd14c17b3b5",
            'Client-Ver': "610143873",
            'Sec-Fetch-Mode': "cors",
            'Service-Time': str(int(time.time() * 1000)),
            'Origin': "https://h5-bj.ninebot.com",
            'Sec-Fetch-Dest': "empty",
            'Business-Type': "1",
            'sys_language': "zh",
            'Sec-Fetch-Site': "same-site",
            'Platform': "h5",
            'Ninebot-Version': "4",
            'Authorization': self.token,
            'Accept-Language': "zh-CN,zh-Hans;q=0.9",
            'RegionX': "bj"
        }

        response = self.request("POST", "https://cn-cbu-gateway.ninebot.com/portal/api/user-sign/v2/sign", json=json_data, headers=headers)
        if response is not None and response.status_code == 200:
            res = self.decrypt_response(response.json()["a"])
            if res['code'] == 0 and res['msg'] == 'Success':
                print(f'[{self.name}] 签到成功：已签到{res["data"]["rewardList"][0]["rewardType"]} 天，获得{res["data"]["rewardList"][0]["rewardValue"]} 经验')
                Log(f'[{self.name}] 签到成功：已签到{res["data"]["rewardList"][0]["rewardType"]} 天，获得{res["data"]["rewardList"][0]["rewardValue"]} 经验')
            else:
                print(f'[{self.name}] 签到失败：{res["msg"]}')
                Log(f'[{self.name}] 签到失败：{res["msg"]}')

    def sign_old(self):
        # 旧版签到
        headers = {
            'User-Agent': "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 Segway v6 C 610053754",
            'Accept': "application/json, text/plain, */*",
            'Content-Type': "application/json",
            'Referer': "https://h5-bj.ninebot.com/",
            'Language': "zh",
            'device_id': self.device_token,
            'Origin': "https://h5-bj.ninebot.com",
            'Sec-Fetch-Dest': "empty",
            'Business-Type': "1",
            'sys_language': "zh",
            'Sec-Fetch-Site': "same-site",
            'Platform': "h5",
            'Authorization': self.token,
            'Accept-Language': "zh-CN,zh-Hans;q=0.9",
        }
        json_data = {"deviceId":self.device_token}
        response = requests.post("https://cn-cbu-gateway.ninebot.com/portal/api/user-sign/v2/sign", json=json_data, headers=headers)
        print(response.text)
        # {"code":540004,"msg":"already signed in, cannot sign in again","key":"already signed in, cannot sign in again","t":1798022499001}

    def get_list(self):
        headers = {
            'User-Agent': "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 Segway v6 C 610143873",
            'Accept': "application/json, text/plain, */*",
            'Referer': "https://h5-bj.ninebot.com/",
            'Language': "zh",
            'X-App-Id': "2e702907-214d-4fd8-94df-4bd14c17b3b5",
            'Client-Ver': "610143873",
            'RegionX': "bj",
            'Service-Time': str(int(time.time() * 1000)),
            'Origin': "https://h5-bj.ninebot.com",
            'Sec-Fetch-Dest': "empty",
            'Business-Type': "1",
            'sys_language': "zh",
            'Sec-Fetch-Site': "same-site",
            'Platform': "h5",
            'Authorization': self.token,
            'Accept-Language': "zh-CN,zh-Hans;q=0.9",
            'Sec-Fetch-Mode': "cors"
        }
        response = self.request("GET", f'https://cn-cbu-gateway.ninebot.com/portal/api/user-sign/v2/blind-box/list?t={int(time.time() * 1000)}', headers=headers)
        if response is not None and response.status_code == 200 and response.json()['code'] == 0:
            print(f'[{self.name}] 获取盲盒列表成功')
            Log(f'[{self.name}] 获取盲盒列表成功')
            notOpenedBoxes = response.json()['data']['notOpenedBoxes']
            ready_open = []
            for box in notOpenedBoxes:
                if box['rewardStatus'] == 1:
                    print(f'[{self.name}] 待开启：{box["awardDays"]} 天盲盒，一共有 {len(box["blindBoxIds"])} 个')
                    Log(f'[{self.name}] 待开启：{box["awardDays"]} 天盲盒，一共有 {len(box["blindBoxIds"])} 个')
                    ready_open.extend(box['blindBoxIds'])
                else:
                    print(f'[{self.name}] {box["awardDays"]} 天盲盒未达标，距离开启还有 {box["leftDaysToOpen"]} 天')
                    Log(f'[{self.name}] {box["awardDays"]} 天盲盒未达标，距离开启还有 {box["leftDaysToOpen"]} 天')
            return ready_open
        elif response is not None:
            print(f'[{self.name}] 获取盲盒列表失败：{response.json()["msg"]}')
            Log(f'[{self.name}] 获取盲盒列表失败：{response.json()["msg"]}')
            return None
        else:
            print(f'[{self.name}] 获取盲盒列表失败：请求重试后仍无响应')
            Log(f'[{self.name}] 获取盲盒列表失败：请求重试后仍无响应')
            return None

    def receive(self, rewardId):
        # 开盲盒
        body = json.dumps({'rewardId': rewardId}, separators=(",", ":"), ensure_ascii=False)
        json_data = {
            "a": self.encrypt(body.encode(), int(time.time() * 1000))
        }

        headers = {
            'User-Agent': "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 Segway v6 C 610143873",
            'Accept': "application/json, text/plain, */*",
            'Content-Type': "application/json",
            'Referer': "https://h5-bj.ninebot.com/",
            'Language': "zh",
            'X-App-Id': "2e702907-214d-4fd8-94df-4bd14c17b3b5",
            'Client-Ver': "0",
            'Sec-Fetch-Mode': "cors",
            'Service-Time': str(int(time.time() * 1000)),
            'Origin': "https://h5-bj.ninebot.com",
            'Sec-Fetch-Dest': "empty",
            'Business-Type': "1",
            'sys_language': "zh",
            'Sec-Fetch-Site': "same-site",
            'Platform': "h5",
            'Ninebot-Version': "4",
            'Authorization': self.token,
            'Accept-Language': "zh-CN,zh-Hans;q=0.9",
            'RegionX': "bj"
        }

        response = self.request("POST", 'https://cn-cbu-gateway.ninebot.com/portal/api/user-sign/v2/blind-box/receive', json=json_data, headers=headers)
        if response is not None and response.status_code == 200:
            res = self.decrypt_response(response.json()["a"])
            if res['code'] == 0 and res['msg'] == 'Success':
                if res['data']['rewardType'] == 2:
                    print(f'[{self.name}] 盲盒开启成功，获得N币： {res["data"]["rewardValue"]}')
                    Log(f'[{self.name}] 盲盒开启成功，获得N币： {res["data"]["rewardValue"]}')
                elif res['data']['rewardType'] == 1:
                    print(f'[{self.name}] 盲盒开启成功，获得经验： {res["data"]["rewardValue"]}')
                    Log(f'[{self.name}] 盲盒开启成功，获得经验： {res["data"]["rewardValue"]}')
                else:
                    print(f'[{self.name}] 盲盒开启成功，{str(res["data"])}')
                    Log(f'[{self.name}] 盲盒开启成功，{str(res["data"])}')
            else:
                print(f'[{self.name}] 盲盒开启失败，错误码' + str(res))
                Log(f'[{self.name}] 盲盒开启失败，错误码' + str(res))



if __name__ == '__main__':
    t = "eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjQ4MzQxMzMyNDY5MDkyMzUyIiwiYXVkaWVuY2UiOiJtb2JpbGUiLCJ1c2VyX25hbWUiOiJudl80NDk2MDc2NzUxIiwiY2xpZW50X2lkIjoidmVoaWNsZV9hcHBfcHJvZCIsInJlZ19kYXRlIjoxNzE3NjY5MzY2LCJhdWQiOlsiaW90LXdlYmFwcCJdLCJhcmVhQ29kZSI6Ijg2IiwicGhvbmUiOiIxNTAxMTYxMTYxOCIsInNjb3BlIjpbInJlYWQiXSwiZXhwIjoxNzk5MTQyOTMzLCJyZWdpb24iOiJiaiIsImp0aSI6ImczRjJvV05fMWFMeXMyRkttWXNxYWIwcTU5MCIsImVtYWlsIjpudWxsfQ.hqbEE2ru8BFwkziQoHOZnAWcz4DtAMNSTziuAIl4houDgt8MWf5WtsZIksxuTo7a43MTqChIc1-X9cGKSq8QnT-DykUmj7waFlRZ6zmghOo1wOf5Ic1y2T2Q59fsU3mqHQnOum3OhZNSDUdsMdxzKvAX1KzNxRNJ50kDmkTParo"
    nb = NineBot('测试账号', "C61213C2-1A34-43DA-A12A-D2A1444AE9F8", t)
    try :
        if 'nb_token' in os.environ:
            nb_token = re.split("@|&", os.environ.get("nb_token"))
            print(f'从环境变量中查找到{len(nb_token)}个账号')
        else:
            nb_token = []
            print('未填写nb_token变量')
            Log('\n未填写nb_token变量')

        if nb_token:
            for t in nb_token:
                name, device_token, user_token = t.split('#')
                if not name or not device_token or not user_token:
                    print(f'nb_token格式错误，请阅读脚本置顶注释')
                    continue
                nb = NineBot(name, device_token, user_token)
                nb.sign_new() # 签到
                receive_list = nb.get_list()
                if receive_list:
                    for box_id in receive_list:
                        nb.receive(box_id)
            print('-' * 50)
            Log('-' * 50)
            Log('\n')
    except Exception as e:
        print(f'发生错误: {str(e)}')

    if isPush:
        try:
            send_notification_message(title='九号出行')  # 发送通知
        except Exception as e:
            print('推送失败:' + str(e))

