import csv
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from app.parser import ChatParseError, _parse_ocr_fallback_lines, parse_upload, summarize_messages


class ParseUploadFallbackTest(unittest.TestCase):
    def test_parse_exported_json_without_wechatmsg(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "chat.json"
            path.write_text(
                json.dumps(
                    {
                        "chat_messages": [
                            {
                                "sender": "Alice",
                                "content": "Lunch?",
                                "timestamp": "2026-08-25 12:00:00",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

            messages = parse_upload(str(path))

        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0].sender, "Alice")
        self.assertEqual(messages[0].content, "Lunch?")

    def test_parse_exported_csv_without_wechatmsg(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "chat.csv"
            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=["sender", "content", "timestamp"])
                writer.writeheader()
                writer.writerow({"sender": "Bob", "content": "Sure", "timestamp": "2026-08-25 12:01:00"})

            messages = parse_upload(str(path))

        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0].sender, "Bob")

    def test_parse_exported_txt_without_wechatmsg(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "chat.txt"
            path.write_text(
                "2026-08-25 12:00:00 Alice: Lunch?\n"
                "2026-08-25 12:01:00 Bob: Sure\n",
                encoding="utf-8",
            )

            messages = parse_upload(str(path))

        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[1].content, "Sure")

    def test_database_without_wechatmsg_points_to_export_fallback(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "chat.db"
            path.write_bytes(b"sqlite placeholder")

            with self.assertRaises(ChatParseError) as raised:
                parse_upload(str(path))

        self.assertIn("不要直接上传微信加密数据库", str(raised.exception))
        self.assertIn("WeChatMsg", str(raised.exception))

    def test_ocr_fallback_without_timestamp_infers_messages(self):
        messages = _parse_ocr_fallback_lines(["微信", "你吃饭了吗", "吃了，刚到家", "Alice: 明天见"])

        self.assertEqual(len(messages), 3)
        self.assertEqual(messages[0].sender, "截图用户A")
        self.assertEqual(messages[1].sender, "截图用户B")
        self.assertEqual(messages[2].sender, "Alice")


class ParsePlatformFormatsTest(unittest.TestCase):
    def _parse(self, name: str, content, encoding: str = "utf-8"):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / name
            if isinstance(content, bytes):
                path.write_bytes(content)
            else:
                path.write_text(content, encoding=encoding)
            return parse_upload(str(path))

    def test_qq_txt_export(self):
        messages = self._parse(
            "qq.txt",
            "消息分组:我的好友\n"
            "================================================================\n"
            "2026-08-25 12:00:03 小明(123456789)\n你吃饭了吗\n第二行\n\n"
            "2026-08-25 12:01:10 我<me@example.com>\n吃了，刚到家\n",
        )
        self.assertEqual([m.sender for m in messages], ["小明", "我"])
        self.assertEqual(messages[0].content, "你吃饭了吗\n第二行")

    def test_whatsapp_ios_txt(self):
        messages = self._parse(
            "chat.txt",
            "[25/08/2026, 12:00:03] Alice: Lunch?\n"
            "[25/08/2026, 12:01:10] Bob: Sure\nstill sure\n"
            "[25/08/2026, 12:02:00] Alice: <Media omitted>\n",
        )
        self.assertEqual(len(messages), 3)
        self.assertEqual(messages[1].content, "Sure\nstill sure")
        self.assertEqual(messages[2].content, "[媒体]")

    def test_whatsapp_android_and_us_txt(self):
        messages = self._parse(
            "chat.txt",
            "25/08/2026, 12:00 - Alice: Lunch?\n"
            "8/25/26, 12:01 PM - Bob: Sure\n"
            "25/08/2026, 12:02 - Messages and calls are end-to-end encrypted.\n",
        )
        self.assertEqual([m.sender for m in messages], ["Alice", "Bob"])
        self.assertEqual(messages[1].timestamp.hour, 12)

    def test_wechat_txt_export(self):
        messages = self._parse(
            "wechat.txt",
            "2026-08-25 12:00:03 小明\n在吗\n小红 2026-08-25 12:01:10\n在的\n",
        )
        self.assertEqual([(m.sender, m.content) for m in messages], [("小明", "在吗"), ("小红", "在的")])

    def test_zip_with_chat_txt(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "WhatsApp Chat.zip"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("_chat.txt", "[25/08/2026, 12:00:03] Alice: Lunch?\n")
                archive.writestr("IMG-0001.jpg", b"fake")
            messages = parse_upload(str(path))
        self.assertEqual(len(messages), 1)
        summary = summarize_messages(messages, "WhatsApp Chat.zip")
        self.assertEqual(summary["platform_guess"], "whatsapp")
        self.assertEqual(summary["participants"], [{"name": "Alice", "count": 1}])

    def test_gbk_encoded_txt(self):
        messages = self._parse(
            "gbk.txt",
            "2026-08-25 12:00:00 小明: 你吃饭了吗\n".encode("gbk"),
        )
        self.assertEqual(messages[0].sender, "小明")
        self.assertEqual(messages[0].content, "你吃饭了吗")

    def test_json_alias_fields_nested_and_dedupe_sort(self):
        payload = {
            "data": {
                "messages": [
                    {"sender_name": "小明", "textContent": "第二条", "createTime": "2026-08-25 12:01:00", "type": 1},
                    {"is_self": True, "msgContent": "", "msgTime": "2026-08-25 12:00:00", "MsgType": 3},
                    {"sender_name": "小明", "textContent": "第二条", "createTime": "2026-08-25 12:01:00", "type": 1},
                    {"talkerName": "小明", "body": "系统", "date": "2026-08-25 12:02:00", "type": 10000},
                ]
            }
        }
        messages = self._parse("chat.json", json.dumps(payload, ensure_ascii=False))
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[0].sender, "我")
        self.assertEqual(messages[0].content, "[图片]")
        self.assertEqual(messages[1].content, "第二条")

    def test_chinese_csv_with_semicolon(self):
        messages = self._parse(
            "chat.csv",
            "发送者;消息内容;时间\n小明;你好;2026-08-25 12:00:00\n",
        )
        self.assertEqual(messages[0].sender, "小明")

    def test_html_export(self):
        messages = self._parse(
            "chat.html",
            "<html><body><div>2026-08-25 12:00:03</div><div>小明</div><div>在吗</div>"
            "<div>小红</div><div>2026-08-25 12:01:10</div><div>在的</div></body></html>",
        )
        self.assertEqual([m.sender for m in messages], ["小明", "小红"])


if __name__ == "__main__":
    unittest.main()
