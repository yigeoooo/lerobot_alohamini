"""Client for the knowledge backend's synchronous robot question endpoint."""

import json
import urllib.error
import urllib.request
from uuid import uuid4

DEFAULT_BACKEND_URL = "http://8.156.42.130:5000/api/v1"


class Conversation:
    """One in-memory conversation for one voice program run."""

    def __init__(self, serial_no: str, base_url: str = DEFAULT_BACKEND_URL):
        self.serial_no = serial_no
        self.base_url = base_url
        self.conversation_id = None
        self.turn_no = 0
        self.pending = None

    def ask(self, question: str) -> str:
        """Continue this process session; preserve unresolved requests for safe retries."""
        serial_no, base_url = self.serial_no, self.base_url
        if not serial_no.strip():
            raise ValueError("请设置 KNOWLEDGE_ROBOT_SERIAL 或 --robot-serial")
        if self.pending is None:
            fields = {"serial_no": serial_no.strip(), "question": question, "request_id": str(uuid4())}
            endpoint = "/robot/query"
            if self.conversation_id is not None:
                endpoint = "/robot/conversations/query"
                fields.update(conversation_id=self.conversation_id, expected_last_turn_no=self.turn_no)
            self.pending = urllib.request.Request(
                base_url.rstrip("/") + endpoint, data=json.dumps(fields).encode("utf-8"),
                headers={"Content-Type": "application/json"}, method="POST",
            )
        else:
            print("正在恢复上一轮未确认的回答，本次新输入未提交。", flush=True)
        request = self.pending
        for attempt in range(3):
            try:
                with urllib.request.urlopen(request, timeout=180) as response:
                    result = json.load(response)
                break
            except urllib.error.HTTPError as exc:
                if exc.code == 504 and attempt < 2:
                    exc.close()
                    continue
                status = exc.code
                exc.close()
                raise RuntimeError(f"知识库请求失败：HTTP {status}，请检查机器人注册、启用和知识库绑定") from None
            except (urllib.error.URLError, TimeoutError):
                if attempt == 2:
                    raise RuntimeError("知识库连接失败或超时；请检查服务地址和网络") from None
        if not isinstance(result, dict) or result.get("code") != 0:
            raise RuntimeError("知识库返回业务错误")
        data = result.get("data")
        if not isinstance(data, dict):
            raise RuntimeError("知识库响应缺少 data")
        cid, turn_no = data.get("conversation_id"), data.get("turn_no")
        if not isinstance(cid, str) or not cid or type(turn_no) is not int or turn_no < 1:
            raise RuntimeError("知识库响应缺少有效会话 ID 或轮次，保留原请求等待重试")
        self.conversation_id, self.turn_no = cid, turn_no
        if data.get("status") not in {"PENDING", "RUNNING"}:
            self.pending = None
        answer = data.get("answer")
        if data.get("status") in {"FAILED", "PENDING", "RUNNING", "CANCELLED"}:
            raise RuntimeError(f"知识库未完成回答：{data.get('status')}")
        if not isinstance(answer, str) or not answer.strip():
            raise RuntimeError("知识库未返回可朗读的回答")
        return answer.strip()
