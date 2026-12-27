import asyncio
import base64
import random
import re
import time

from astrbot.api import logger
from astrbot.api.event import filter
from astrbot.api.star import Context, Star
from astrbot.core import AstrBotConfig
from astrbot.core.message.components import Plain, Record
from astrbot.core.platform import AstrMessageEvent

from .core.client import GSVApiClient, GSVRequestResult
from .core.config import PluginConfig
from .core.emotion import EmotionJudger
from .core.entry import EntryManager
from .core.local_data import LocalDataManager
from .core.service import GPTSoVITSService

ALLOWED_NON_PLAIN = {"At", "Reply"}
KANA_RE = re.compile(r"[\u3040-\u30ff]")
CLEAN_MD_RE = re.compile(r"[*`#_~>\[\]（）()【】]")

KANJI_RE = re.compile(r"[\u4e00-\u9fff]")
SKIP_VOICE_PATTERNS = (
    ":(",
    "在调用插件",
    "出现异常",
    "Traceback",
    "输入歌曲序号",
    "输入模型序号",
    "请回复序号",
    "为您找到以下歌曲",
    "好的！正在使用 RVC",
    "好的！正在使用 SVC",
    "翻唱完成，总用时",
    "刷新 RVC 模型",
    "刷新 SVC 模型",
    "选择超时，操作已取消",
    "已选歌曲:",
    "已识别视频：",
    "用法: /",
    "可用人声分离模型",
    "当前没有可用的 RVC",
    "当前没有可用的 SVC",
    "没能找到这首歌",
    "没能找到这个视频",
    "生成失败，后端",
    "生成超时了",
    "生成时发生严重错误",
)
JA_KANA_FIX = (
    ("神戸小鳥", "かんべことり"),
    ("神户小鸟", "かんべことり"),
    ("神戸", "かんべ"),
    ("神户", "かんべ"),
    ("小鳥", "ことり"),
    ("小鸟", "ことり"),
    ("天王寺瑚太朗", "てんのうじこたろう"),
    ("瑚太朗", "こたろう"),
    ("鳳ちはや", "おおとりちはや"),
    ("凤千早", "おおとりちはや"),
    ("千早", "ちはや"),
    ("中津静流", "なかつしずる"),
    ("静流", "しずる"),
    ("千里朱音", "せんりあかね"),
    ("朱音", "あかね"),
    ("此花ルチア", "このはなるちあ"),
    ("露西娅", "るちあ"),
    ("風祭", "かざまつり"),
    ("风祭", "かざまつり"),
    ("ちびもす", "ちびもす"),
    ("琪比摩斯", "ちびもす"),
    ("オカルト研究会", "おかるつけんきゅうかい"),
    ("超自研", "おかけん"),
)

JA_TRANSLATE_SYSTEM = (
    "你是专业的二次元日语语音合成（TTS）假名台本译者。请把输入的中文聊天回复翻译成自然、口语化、温柔亲切的少女日语台词，保留原句的情绪和语气。\n"
    "必须绝对遵守以下规则（极其重要）：\n"
    "1. 【严禁出现任何汉字！】所有日语词汇都必须完全改写成【平假名（ひらがな）和片假名（カタカナ）】！包括常见汉字也一律用假名写出（例如：私→わたし、今日→きょう、大好き→だいすき、ありがとう→ありがとう、大丈夫→だいじょうぶ）。\n"
    "2. 专有名词读音必须严格按以下假名输出：神户小鸟→かんべことり、神户→かんべ、小鸟→ことり、瑚太朗→こたろう、千早→ちはや、静流→しずる、朱音→あかね、露西娅→るちあ、风祭→かざまつり、琪比摩斯→ちびもす、超自研→おかけん。\n"
    "3. 只输出最终纯假名日语台词，绝对不要输出任何汉字、解释、罗马音、括号动作、引号或 Emoji。\n"
    "4. 仅允许使用平假名、片假名、长音符「ー」、日文标点「、」「。」「？」「！」自然断句。"
)


class GPTSoVITSPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.cfg = PluginConfig(config, context)
        self.local_data = LocalDataManager(self.cfg)
        self.entry_mgr = EntryManager(self.cfg)
        self.client = GSVApiClient(self.cfg)
        self.judger = EmotionJudger(self.cfg)
        self.service = GPTSoVITSService(self.cfg, self.client, self.local_data)
        self._recent_decorating: dict[str, float] = {}
        self._bg_tasks: set[asyncio.Task] = set()

    async def initialize(self):
        if self.cfg.enabled:
            await self.service.load_model()
        self._install_send_message_hook()

    def _install_send_message_hook(self):
        ctx = self.context
        setattr(ctx, "_gsv_active_plugin", self)
        if hasattr(ctx, "_gsv_orig_send_message"):
            return
        orig_send = ctx.send_message
        setattr(ctx, "_gsv_orig_send_message", orig_send)

        async def gsv_patched_send_message(session, message_chain):
            plugin = getattr(ctx, "_gsv_active_plugin", None)
            # First send the original Chinese text immediately
            ret = await orig_send(session, message_chain)
            if plugin is not None and plugin.cfg.enabled and message_chain is not None:
                chain = getattr(message_chain, "chain", None)
                if chain:
                    sess_key = str(session)
                    last_t = plugin._recent_decorating.get(sess_key, 0.0)
                    # Skip duplicate triggers caused by splitter sub-segments right after decorating
                    if time.monotonic() - last_t > 12.0:
                        text = plugin._extract_plain_text(chain, "send_message")
                        if text:
                            plugin._schedule_ja_voice(
                                text=text,
                                event=None,
                                session=session,
                                chain_cls=type(message_chain),
                                orig_send=orig_send,
                                source="send_message",
                            )
            return ret

        ctx.send_message = gsv_patched_send_message
        logger.info("[GSV-Kotori] 已启用：中文文字保留 + 自动日文小鸟语音模式")

    async def terminate(self):
        if getattr(self.context, "_gsv_active_plugin", None) is self:
            setattr(self.context, "_gsv_active_plugin", None)
        for t in list(self._bg_tasks):
            t.cancel()
        await self.client.close()

    @staticmethod
    def _cleanup_cloud_copy(res: GSVRequestResult | None) -> None:
        """Remove local cloud disk copy after sending voice to save cloud storage."""
        if not res or not getattr(res, "file_path", None):
            return
        try:
            import os
            if os.path.isfile(res.file_path):
                os.remove(res.file_path)
        except Exception as err:
            logger.debug(f"[GSV] 清理云端语音副本失败: {err}")

    @staticmethod
    def _to_record(res: GSVRequestResult) -> Record:
        # Prefer in-memory base64 for short TTS clips (~150KB) so cloud disk copy can be deleted immediately
        if res.data:
            b64 = base64.b64encode(res.data).decode()
            return Record.fromBase64(b64)

        if res.file_path:
            try:
                return Record.fromFileSystem(res.file_path)
            except Exception:
                logger.warning(f"[GSV] 无法读取文件：{res.file_path}")

        raise ValueError("无法获取结果数据")

    def _extract_plain_text(self, chain: list, source: str) -> str | None:
        cfg = self.cfg.auto
        seg_types = [type(seg).__name__ for seg in chain]
        if any(t == "Record" for t in seg_types):
            return None

        for seg in chain:
            tname = type(seg).__name__
            if not isinstance(seg, Plain) and tname not in ALLOWED_NON_PLAIN:
                logger.info(f"[GSV-Kotori][{source}] 跳过非纯文本消息链: {seg_types}")
                return None

        plain_texts = [seg.text for seg in chain if isinstance(seg, Plain) and seg.text]
        combined_text = "\n".join(plain_texts).strip()
        if not combined_text:
            return None
        if any(pat in combined_text for pat in SKIP_VOICE_PATTERNS):
            logger.info(f"[GSV-Kotori][{source}] 跳过系统/插件提示文本: {combined_text[:30]}")
            return None
        if len(combined_text) > cfg.max_msg_len:
            logger.info(f"[GSV-Kotori][{source}] 跳过超长文本 ({len(combined_text)}>{cfg.max_msg_len})")
            return None
        if random.random() > cfg.tts_prob:
            return None
        return combined_text

    @staticmethod
    def _apply_kana_fix(s: str) -> str:
        for k, v in JA_KANA_FIX:
            s = s.replace(k, v)
        return s

    async def _translate_to_ja(self, text: str, umo: str | None) -> str:
        pre = self._apply_kana_fix(text).strip()
        # Already pure kana Japanese (no kanji left) -> use directly
        if len(KANA_RE.findall(pre)) >= 2 and not KANJI_RE.search(pre):
            return pre

        try:
            provider = None
            try:
                provider = self.cfg.get_judge_provider(umo)
            except Exception:
                providers = self.context.get_all_providers()
                if providers:
                    provider = providers[0]
            if provider is None:
                logger.warning("[GSV-Kotori] 未找到可用 LLM，直接用原文本合成")
                return pre

            resp = await provider.text_chat(
                system_prompt=JA_TRANSLATE_SYSTEM,
                prompt=pre,
            )
            ja = (getattr(resp, "completion_text", "") or "").strip()
            ja = ja.strip("「」\"' ")
            ja = CLEAN_MD_RE.sub("", ja).strip()
            ja = self._apply_kana_fix(ja)

            # If LLM still emitted kanji, do one fast kana-only rewrite pass
            if ja and KANJI_RE.search(ja):
                resp2 = await provider.text_chat(
                    system_prompt="将输入的日文句子中的每一个汉字全部改写成平假名或片假名，禁止保留任何汉字，只输出改写后的纯假名日文。",
                    prompt=ja,
                )
                ja2 = (getattr(resp2, "completion_text", "") or "").strip()
                ja2 = CLEAN_MD_RE.sub("", ja2.strip("「」\"' ")).strip()
                ja2 = self._apply_kana_fix(ja2)
                if ja2 and len(KANA_RE.findall(ja2)) >= 2:
                    ja = ja2

            if ja:
                logger.info(f"[GSV-Kotori] 中->纯假名日语翻译完成: {text[:24]} => {ja[:42]}")
                return ja
        except Exception as e:
            logger.warning(f"[GSV-Kotori] 日语翻译失败，回退中文语音: {e}")
        return pre

    async def _get_emotion_params(
        self, event: AstrMessageEvent | None, text: str
    ) -> dict | None:
        entry = None
        if event is not None and self.cfg.judge.enabled_llm:
            labels = self.entry_mgr.get_names()
            emotion = await self.judger.judge_emotion(event, text=text, labels=labels)
            if emotion:
                entry = self.entry_mgr.get_entry(emotion)

        if entry is None:
            entry = self.entry_mgr.match_entry(text)

        return entry.to_params() if entry else None

    def _schedule_ja_voice(
        self,
        *,
        text: str,
        event: AstrMessageEvent | None,
        session,
        chain_cls,
        orig_send,
        source: str,
    ):
        async def _worker():
            try:
                umo = event.unified_msg_origin if event is not None else (str(session) if session else None)
                # Match emotion against original Chinese text first
                emotion_params = await self._get_emotion_params(event, text)
                ja_text = await self._translate_to_ja(text, umo)
                is_ja = len(KANA_RE.findall(ja_text)) >= 2

                extra = dict(emotion_params) if emotion_params else {}
                extra["text_lang"] = "ja" if is_ja else "zh"
                extra["text_split_method"] = "cut2"

                logger.info(f"[GSV-Kotori][{source}] 开始合成日语小鸟语音 (lang={extra['text_lang']}): {ja_text[:36]}")
                res = await self.service.inference(ja_text, extra_params=extra)
                if not bool(res):
                    logger.error(f"[GSV-Kotori][{source}] 合成失败: {res.error}")
                    return

                rec = self._to_record(res)
                if event is not None:
                    await event.send(event.chain_result([rec]))
                elif orig_send is not None and session is not None and chain_cls is not None:
                    await orig_send(session, chain_cls([rec]))
                logger.info(f"[GSV][{source}] 日文语音发送成功 ({res.size} bytes)，已清理云端副本")
                self._cleanup_cloud_copy(res)
            except Exception as e:
                logger.error(f"[GSV-Kotori][{source}] 日文语音后台任务异常: {e}", exc_info=True)

        task = asyncio.create_task(_worker())
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    @filter.on_decorating_result(priority=150)
    async def on_decorating_result(self, event: AstrMessageEvent):
        """保留中文文字，同时异步附发一条日文小鸟语音"""
        if not self.cfg.enabled:
            return
        result = event.get_result()
        if not result or not result.chain:
            return
        if self.cfg.auto.only_llm_result and not result.is_llm_result():
            return

        text = self._extract_plain_text(result.chain, "decorating")
        if not text:
            return

        # Mark session so splitter sub-segments won't duplicate voice
        self._recent_decorating[str(event.unified_msg_origin)] = time.monotonic()
        # Keep result.chain intact (Chinese text sends immediately), send Japanese voice right after
        self._schedule_ja_voice(
            text=text,
            event=event,
            session=event.unified_msg_origin,
            chain_cls=None,
            orig_send=getattr(self.context, "_gsv_orig_send_message", None),
            source="decorating",
        )

    @filter.command("说", alias={"gsv", "GSV"}, priority=100)
    async def on_command(self, event: AstrMessageEvent):
        """/说 <内容>, 自动翻成日语并合成小鸟语音（本身为日语则直接念）"""
        if not self.cfg.enabled:
            return

        text = event.message_str.partition(" ")[2].strip()
        if not text:
            yield event.plain_result("用法：/说 你想让小鸟说的话")
            return
        ja_text = await self._translate_to_ja(text, event.unified_msg_origin)
        is_ja = len(KANA_RE.findall(ja_text)) >= 2
        logger.info(f"[GSV-Kotori][cmd] 手动合成 (lang={'ja' if is_ja else 'zh'}): {ja_text[:36]}")
        res = await self.service.inference(
            ja_text, extra_params={"text_lang": "ja" if is_ja else "zh", "text_split_method": "cut2"}
        )

        if not bool(res):
            yield event.plain_result(res.error)
            return

        rec = self._to_record(res)
        self._cleanup_cloud_copy(res)
        yield event.chain_result([rec])

    @filter.command("重启GSV", alias={"重启gsv"}, priority=100)
    async def tts_control(self, event: AstrMessageEvent):
        """重启GPT_SoVITS"""
        if not self.cfg.enabled:
            return
        yield event.plain_result("重启TTS中...(报错信息请忽略，等待一会即可完成重启)")
        await self.service.restart()

    @filter.llm_tool()
    async def gsv_tts(self, event: AstrMessageEvent, message: str = ""):
        """
        用日语小鸟语音输出要讲的话
        Args:
            message(string): 要讲的话
        """
        if not isinstance(message, str) or not message.strip():
            return "message must not be blank"

        try:
            emotion_params = await self._get_emotion_params(event, message)
            ja_text = await self._translate_to_ja(message, event.unified_msg_origin)
            is_ja = len(KANA_RE.findall(ja_text)) >= 2
            extra = dict(emotion_params) if emotion_params else {}
            extra["text_lang"] = "ja" if is_ja else "zh"
            extra["text_split_method"] = "cut2"
            res = await self.service.inference(ja_text, extra_params=extra)
            if not bool(res):
                return res.error
            seg = self._to_record(res)
            await event.send(event.chain_result([seg]))
            self._cleanup_cloud_copy(res)
        except Exception as e:
            return str(e)
