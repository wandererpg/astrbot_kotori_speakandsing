import os
import sys
import time
import json
import numpy as np
import soundfile as sf
import librosa
import torch

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GSV_ROOT = os.path.join(ROOT_DIR, "GPT-SoVITS")
OUT_DIR = os.path.join(ROOT_DIR, "kotori_rvc_dataset", "raw")
if "--out-dir" in sys.argv:
    _idx = sys.argv.index("--out-dir")
    if _idx + 1 < len(sys.argv):
        OUT_DIR = sys.argv[_idx + 1]
os.makedirs(OUT_DIR, exist_ok=True)

os.chdir(GSV_ROOT)
sys.path.insert(0, GSV_ROOT)
sys.path.insert(0, os.path.join(GSV_ROOT, "GPT_SoVITS"))

from TTS_infer_pack.TTS import TTS, TTS_Config

REF_DIR = os.path.join(GSV_ROOT, "kotori_references")
REFS = {
    "daily": (
        os.path.join(REF_DIR, "KotoriV2_daily_202101431.wav"),
        "これでも情報収集力にかけては、市内随一なんだよ",
    ),
    "gentle": (
        os.path.join(REF_DIR, "KotoriV2_gentle_206208983.wav"),
        "宿り木の記録にも、そのことについては残されていないの",
    ),
    "playful": (
        os.path.join(REF_DIR, "KotoriV2_playful_101600694.wav"),
        "そうだね。ついでに初対面に対する態度でもないね",
    ),
    "tease": (
        os.path.join(REF_DIR, "KotoriV2_tease_201400374.wav"),
        "お脳によく効くチョメチョメ成分がね？",
    ),
}

# Format: (style_key, lang, text)
# Designed for broad vowel/consonant/pitch/register coverage for 48kHz singing RVC v2.
CORPUS = [
    # --- Japanese: daily (warm mid register, rich morae & vowels) ---
    ("daily", "all_ja", "おはよう、こたろう！今日もいい天気だね、風祭の空がすごくきれいだよ。"),
    ("daily", "all_ja", "朝露に濡れた葉っぱがきらきら光って、森の中までいい香りが広がっているの。"),
    ("daily", "all_ja", "ほら、ぼーっとしてないで早く行こうよ。遅刻したらまた怒られちゃうからね。"),
    ("daily", "all_ja", "昨日見つけた小さな花、今朝見に行ったらちゃんと咲いていたんだよ。嬉しかったな。"),
    ("daily", "all_ja", "部室のお茶、新しく淹れ直しておいたから、冷めないうちにゆっくり飲んでね。"),
    ("daily", "all_ja", "窓から入る風が気持ちいいね。こういう穏やかな午後がずっと続けばいいのに。"),
    ("daily", "all_ja", "ねえねえ、今日のお昼ごはん、購買の焼きそばパン買えた？私にも一口ちょうだい。"),
    ("daily", "all_ja", "植物ってね、毎日ちゃんと声をかけてあげると、本当に元気に育ってくれるんだよ。"),
    ("daily", "all_ja", "商店街の帰り道、夕焼けがオレンジ色に染まって、なんだか懐かしい気持ちになったよ。"),
    ("daily", "all_ja", "地図を広げて調べたんだけど、あの古い並木道の先に静かな公園があるんだって。"),
    ("daily", "all_ja", "うーん、これはちょっと難しい問題だね。でもみんなで考えればきっと答えが見つかるよ。"),
    ("daily", "all_ja", "雨が上がったあとのアスファルトの匂いって、なんだか夏のはじまりって感じがするよね。"),
    ("daily", "all_ja", "こたろうって、いつも無茶ばっかりするんだから。少しは自分の体も大切にしてよね。"),
    ("daily", "all_ja", "ノートにまとめた観察記録、きれいに書けたからあとで見せてあげるね。"),
    ("daily", "all_ja", "学校の屋上から見る街並みは、緑が多くて本当にのどかだなあって思うんだ。"),
    ("daily", "all_ja", "あ、ちょうちょが飛んでる！青い羽根がひらひら揺れて、すごくかわいいよ。"),
    ("daily", "all_ja", "季節が巡るたびに、森の景色も音も少しずつ変わっていくのが面白いんだよね。"),
    ("daily", "all_ja", "約束したからね、今度の日曜日は絶対にお弁当を持って丘の上までピクニックに行こうね。"),
    ("daily", "all_ja", "困ったことがあったら遠慮しないでいつでも言ってね。私にできることなら手伝うから。"),
    ("daily", "all_ja", "夕方になるとひぐらしが鳴き始めて、少し涼しい風が吹き抜けていくんだ。"),
    ("daily", "all_ja", "図書室の奥の棚で、昔の風祭について書かれた面白い本を見つけたんだよ。"),
    ("daily", "all_ja", "ふわふわした白い雲がゆっくり流れていくのを眺めていると、時間を忘れちゃうね。"),
    ("daily", "all_ja", "さあ、準備はばっちりだよ！カメラも水筒も持ったし、出発進行ー！"),
    ("daily", "all_ja", "お花の種を植えてから芽が出るまで、毎日わくわくしながら待っている時間が好きなの。"),
    ("daily", "all_ja", "遠くで電車の走る音が聞こえるね。放課後のこの静かな空気、私すごく好きだよ。"),
    ("daily", "all_ja", "ほら見て、クローバーの中に四つ葉があったよ！きっといいことが起きる予感だね。"),
    ("daily", "all_ja", "冷たい麦茶を飲みながら、縁側でスイカを食べるのが一番の贅沢だと思うんだ。"),
    ("daily", "all_ja", "昨日より少しだけ気温が下がったみたい。羽織るものを持ってきて正解だったね。"),
    ("daily", "all_ja", "みんなの笑い声が聞こえると、なんだか胸の奥がぽかぽか温かくなってくるの。"),
    ("daily", "all_ja", "道端に咲いている名もない草花にも、それぞれ素敵な物語があるんだよ。"),

    # --- Japanese: gentle (lyrical, sustained vowels, soft ballad register) ---
    ("gentle", "all_ja", "静かな夜空に、たくさんの星がまたたいて、遠い記憶をそっと照らしているの。"),
    ("gentle", "all_ja", "やわらかな木漏れ日が揺れる森の奥で、風のささやきに耳を澄ませてみて。"),
    ("gentle", "all_ja", "どんなに長い夜でも、朝が来れば必ずやさしい光が世界を包み込んでくれるから。"),
    ("gentle", "all_ja", "ねえ、もしも時間が止まってしまったら、私たちはこのままずっと一緒にいられるのかな。"),
    ("gentle", "all_ja", "透き通るような青い空の下、白い花びらがふわりと舞い落ちていくのをただ見つめていたの。"),
    ("gentle", "all_ja", "心の奥にしまい込んだ大切な願いごとは、誰にも言わずにそっと抱きしめておくんだ。"),
    ("gentle", "all_ja", "雨音が優しく窓を叩く夜は、少しだけ切なくて、でもどこか安心する気持ちになるの。"),
    ("gentle", "all_ja", "あなたがそこにいてくれるだけで、私の世界はこんなにも温かくて優しい色になるんだよ。"),
    ("gentle", "all_ja", "遠い昔に聞いた子守唄のメロディーが、ふとした瞬間に胸の奥で優しく響くの。"),
    ("gentle", "all_ja", "もう大丈夫だよ、怖い夢なんてすぐに消えてしまうから、ゆっくり目を閉じて休んでね。"),
    ("gentle", "all_ja", "水面に映った月がゆらゆら揺れて、まるで銀色の宝石を散りばめたみたいに美しいね。"),
    ("gentle", "all_ja", "季節が移り変わってすべてが変わってしまっても、この場所で交わした約束だけは忘れないよ。"),
    ("gentle", "all_ja", "そよ風が頬を撫でるたびに、懐かしい夏の匂いと、あなたの優しい声がよみがえるの。"),
    ("gentle", "all_ja", "涙がこぼれそうな時は、無理して笑わなくてもいいんだよ。私がそばにいるからね。"),
    ("gentle", "all_ja", "永遠なんてないのかもしれないけれど、今この瞬間のぬくもりだけは本物だと信じたいの。"),
    ("gentle", "all_ja", "森の奥深くで眠る古い大樹は、何百年ものあいだずっとこの街を見守り続けてきたんだよ。"),
    ("gentle", "all_ja", "ありがとう、こたろう。今まで言えなかったけれど、ずっとずっと感謝していたんだよ。"),
    ("gentle", "all_ja", "朝の霧がゆっくり晴れていくように、胸のつかえも少しずつ軽くなっていく気がするの。"),
    ("gentle", "all_ja", "手と手をつないで歩いていれば、どんなに険しい道だってきっと乗り越えていけるよね。"),
    ("gentle", "all_ja", "夢の中で見た花畑は、現実よりもずっと鮮やかで、甘い香りが満ちあふれていたの。"),
    ("gentle", "all_ja", "淡い桜色の風が吹き抜けて、新しい季節の扉がそっと開かれる音が聞こえたよ。"),
    ("gentle", "all_ja", "言葉にしなくても伝わる想いがあるって、あなたと出会って初めて知ることができたの。"),
    ("gentle", "all_ja", "静寂に包まれた森の中で、小さな命の鼓動が確かに息づいているのを感じるよ。"),
    ("gentle", "all_ja", "いつかまた同じ空の下で笑い合える日を夢見て、私は今日も前に歩いていくね。"),
    ("gentle", "all_ja", "ほら、耳を澄ませてみて。遠くのせせらぎと葉擦れの音が、優しい歌みたいに聞こえるでしょ。"),
    ("gentle", "all_ja", "大切なものを守るためなら、私は何度だって立ち上がれる。そう心に決めたんだ。"),

    # --- Japanese: playful (bright, high-energy, upper register for chorus) ---
    ("playful", "all_ja", "やったー！大成功だよ！ほら見て見て、思った以上にすごいきれいにできたじゃない！"),
    ("playful", "all_ja", "わあーっ、すごい眺めだね！海まで見えそうなくらい遠くまで見渡せるよー！"),
    ("playful", "all_ja", "えへへ、秘密基地みたいでわくわくするね！さあ、今日はどんな大冒険が待ってるかな！"),
    ("playful", "all_ja", "こらーっ、こたろう！また勝手につまみ食いしようとしたでしょ！見逃さないんだから！"),
    ("playful", "all_ja", "いっくよー！せーのっ、ジャンプ！わはは、風を切って走るのって最高に気持ちいいね！"),
    ("playful", "all_ja", "すっごいよ！流れ星だー！ねえねえ、今のうちにお願いごと三回唱えなきゃ！"),
    ("playful", "all_ja", "おーい、みんなー！こっちこっち！すごく綺麗な花畑を見つけたから早く来てー！"),
    ("playful", "all_ja", "ラララー、るんるん気分で歩いちゃおう！今日はなんだかいいことばっかり起きそうなんだもん！"),
    ("playful", "all_ja", "うわあ、おいしそうなケーキがいっぱい並んでる！どれにしようか迷っちゃうなあ！"),
    ("playful", "all_ja", "じゃんじゃん行こう！迷ってる暇なんてないよ、今すぐ飛び出さなくちゃもったいない！"),
    ("playful", "all_ja", "びっくりしたあ！急に後ろから声をかけるなんてずるいよ、心臓が飛び出るかと思った！"),
    ("playful", "all_ja", "見て見て、この花冠！自分で編んでみたんだけど、どうかな、似合ってるかなあ？"),
    ("playful", "all_ja", "よーし、気合を入れて頑張るぞー！おーっ！絶対に一番乗りしてみせるからね！"),
    ("playful", "all_ja", "きらきら光る夏の海へ、みんなで一緒に駆け出そう！波の音が呼んでいるよ！"),
    ("playful", "all_ja", "あははっ、そんな真剣な顔してどうしたの？変な顔になってて思わず笑っちゃったよ！"),
    ("playful", "all_ja", "ミュージックスタート！リズムに合わせて手を叩いて、みんなで楽しく歌おうよー！"),
    ("playful", "all_ja", "お待たせー！とっておきの特製ドリンクを持ってきたよ、ぐびっと飲んで元気出してね！"),
    ("playful", "all_ja", "すごいすごい！虹が出てるよ！しかも二重になってて、空いっぱいに広がってるの！"),
    ("playful", "all_ja", "絶対に負けないからね！勝負はここからだよ、全力でぶつかっていくんだから！"),
    ("playful", "all_ja", "ふふーん、どうだまいったか！私にかかればこれくらい朝飯前なんだからねー！"),
    ("playful", "all_ja", "わくわくが止まらないよ！新しい世界へ一歩踏み出す瞬間って、どうしてこんなに輝くんだろう！"),
    ("playful", "all_ja", "みんなで声を合わせて届けよう！この空の向こうまで響き渡るくらい大きな声で！"),

    # --- Japanese: tease (wide intonation, rising pitch contours) ---
    ("tease", "all_ja", "おやおや、こたろうくん？なんだか顔が赤くなってるみたいだけど、気のせいかなあ？"),
    ("tease", "all_ja", "ふふっ、そういう照れ隠しってすぐ顔に出ちゃうんだから、ほんと分かりやすいよね？"),
    ("tease", "all_ja", "ねえねえ、もしかして今すっごく面白いこと隠してるでしょ？正直に白状しなさい？"),
    ("tease", "all_ja", "あれれー？さっきまであんなに強気だったのに、急に静かになっちゃったね？"),
    ("tease", "all_ja", "まあまあ、そんなに慌てなくても大丈夫だよ。ちょっとからかってみただけなんだから。"),
    ("tease", "all_ja", "へえー、意外だねえ！こたろうにもそんなロマンチックな一面があったんだ？"),
    ("tease", "all_ja", "どーしよっかなあ、教えてあげようかなあ、それとももう少し秘密にしておこうかなあ？"),
    ("tease", "all_ja", "むふふ、私の作戦どおりに引っかかってくれてありがとうね。大成功だよ！"),
    ("tease", "all_ja", "ちょっとちょっと、今のセリフもう一回言ってみてよ。録音しておきたいくらい素敵だったよ？"),
    ("tease", "all_ja", "ほんとにそれでいいの？あとで後悔しても、私は知らないんだからねー？"),
    ("tease", "all_ja", "あらら、また寝ぐせがついてるよ。ほらじっとしてて、今すぐ直してあげるから。"),
    ("tease", "all_ja", "なるほどなるほど、つまり私のお手伝いをしてくれるってことだよね？助かるなあ！"),
    ("tease", "all_ja", "えーっ、本気で言ってるの？冗談だと思ったのに、案外すごいこと考えつくんだね？"),
    ("tease", "all_ja", "ふっふっふ、この小鳥ちゃんに隠し事ができると思ったら大間違いなんだよ？"),

    # --- Mandarin Chinese cross-lingual (lyrics/singing phoneme coverage) ---
    ("daily", "all_zh", "早上好呀，今天风祭市的微风好舒服，阳光透过树叶洒下来闪闪发光呢。"),
    ("daily", "all_zh", "你看那片云朵像不像一只软绵绵的小兔子，正慢悠悠地飘过蓝色的天空。"),
    ("daily", "all_zh", "我刚刚泡好了温热的红茶，趁着现在香气最浓的时候，快来一起休息一下吧。"),
    ("daily", "all_zh", "只要用心去照料每一株植物，它们都会悄悄记住你的声音，开出最漂亮的花朵。"),
    ("daily", "all_zh", "雨后的街道倒映着晚霞的颜色，空气里带着青草和泥土的清新味道，真好闻呀。"),
    ("daily", "all_zh", "放学后的走廊安安静静的，远处操场上传来阵阵微风，这样的午后让人好怀念。"),
    ("daily", "all_zh", "别总是皱着眉头啦，遇到解决不了的难题，我们可以坐下来慢慢商量呀。"),
    ("daily", "all_zh", "走过长长的林荫小道，穿过洒满阳光的木桥，就能听见清澈的小溪潺潺流淌。"),
    ("gentle", "all_zh", "夜晚的星光轻轻落在窗前，像一首温柔的歌谣，陪伴着我们度过漫长的时光。"),
    ("gentle", "all_zh", "如果时间能够停留在这一刻，我想和你一起静静地听风吹过树梢的声音。"),
    ("gentle", "all_zh", "白色的花瓣随风飘落，在清澈的水面上荡起一圈又一圈温柔的涟漪。"),
    ("gentle", "all_zh", "就算前方的路途遥远又迷茫，只要牵着彼此的手，心里就会涌起无限的勇气。"),
    ("gentle", "all_zh", "把心底最珍贵的愿望折进纸飞机里，迎着柔和的晚风，让它飞向遥远的天际吧。"),
    ("gentle", "all_zh", "轻声哼唱起记忆里熟悉的旋律，那些温暖的画面仿佛就在眼前慢慢浮现出来。"),
    ("gentle", "all_zh", "不要害怕黑夜的孤单，当黎明的第一缕光亮起，整个世界都会重新绽放光彩。"),
    ("gentle", "all_zh", "谢谢你一直陪在我身边，这份温柔的回忆，无论过多少年我都不会忘记的。"),
    ("gentle", "all_zh", "微风拂过耳畔，带来远方花海的芬芳，也带来了属于我们的小小奇迹。"),
    ("gentle", "all_zh", "愿每一场相遇都像春日暖阳一样明媚，愿每一段旋律都轻轻落在心坎上。"),
    ("playful", "all_zh", "太棒啦，我们终于成功了！快看快看，这比想象中还要漂亮一百倍呢！"),
    ("playful", "all_zh", "出发吧，趁着阳光正好，一起奔向那片盛开着无数鲜花的山丘吧！"),
    ("playful", "all_zh", "哇，天边出现了一道好大的彩虹，颜色好鲜艳，快来许个愿望吧！"),
    ("playful", "all_zh", "跟着欢快的节拍一起拍手歌唱吧，把所有的烦恼都通通抛到九霄云外去！"),
    ("playful", "all_zh", "哈哈，你刚才的表情实在太有趣啦，害得我差点忍不住笑出声来了呢！"),
    ("playful", "all_zh", "准备好迎接全新的冒险了吗？深吸一口气，朝着梦想的方向全力冲刺吧！"),
    ("playful", "all_zh", "夏日的海浪拍打着金色的沙滩，闪耀着光芒的青春才刚刚拉开序幕哦！"),
    ("tease", "all_zh", "哎呀呀，怎么突然不说话了呢，是不是偷偷藏了什么好玩的小秘密呀？"),
    ("tease", "all_zh", "哼哼，你的小心思全都写在脸上啦，想瞒过我的眼睛可没那么容易哦。"),
    ("tease", "all_zh", "真的决定好了吗？要是待会儿反悔的话，我可不会轻易放过你呢。"),
]


def save_clean_48k(audio_f: np.ndarray, sr: int, out_path: str):
    if audio_f.ndim > 1:
        audio_f = audio_f.mean(axis=1)
    audio_f = audio_f.astype(np.float32)
    if sr != 48000:
        audio_f = librosa.resample(audio_f, orig_sr=sr, target_sr=48000)
        sr = 48000
    # Trim leading/trailing silence gently (-42 dB) with 150ms safety margin
    trimmed, idx = librosa.effects.trim(audio_f, top_db=42)
    margin = int(0.15 * sr)
    start = max(0, idx[0] - margin)
    end = min(len(audio_f), idx[1] + margin)
    audio_f = audio_f[start:end]
    peak = float(np.max(np.abs(audio_f))) if len(audio_f) else 0.0
    if peak > 0.92:
        audio_f = audio_f * (0.90 / peak)
    rms = float(np.sqrt(np.mean(audio_f ** 2))) if len(audio_f) else 0.0
    dur = len(audio_f) / float(sr)
    sf.write(out_path, audio_f, sr, subtype="PCM_16")
    return dur, rms, peak


def copy_authentic_seeds():
    seeds = [
        ("seed_ref_daily.wav", os.path.join(REF_DIR, "KotoriV2_daily_202101431.wav")),
        ("seed_ref_gentle.wav", os.path.join(REF_DIR, "KotoriV2_gentle_206208983.wav")),
        ("seed_ref_playful.wav", os.path.join(REF_DIR, "KotoriV2_playful_101600694.wav")),
        ("seed_ref_tease.wav", os.path.join(REF_DIR, "KotoriV2_tease_201400374.wav")),
        ("seed_sample_ja01.wav", os.path.join(ROOT_DIR, 'Rewrite-Kotori-GPT-SoVITS-v5', 'samples', 'ja_01_daily_cheerful.wav')),
        ("seed_sample_ja03.wav", os.path.join(ROOT_DIR, 'Rewrite-Kotori-GPT-SoVITS-v5', 'samples', 'ja_03_gentle_whisper.wav')),
        ("seed_sample_zh01.wav", os.path.join(ROOT_DIR, 'Rewrite-Kotori-GPT-SoVITS-v5', 'samples', 'zh_01_daily_cheerful.wav')),
    ]
    total = 0.0
    for name, src in seeds:
        if not os.path.exists(src):
            continue
        dst = os.path.join(OUT_DIR, name)
        wav, sr = sf.read(src, dtype="float32")
        dur, rms, _ = save_clean_48k(wav, sr, dst)
        total += dur
        print(f"[SEED] {name}: dur={dur:.2f}s rms={rms:.4f}")
    return total


def main():
    t_start = time.perf_counter()
    total_dur = copy_authentic_seeds()
    print(f"Authentic seed audio total: {total_dur:.1f}s")

    cfg_dict = {
        "custom": {
            "device": "cuda",
            "is_half": True,
            "version": "v5dev",
            "t2s_weights_path": "GPT_weights_v5dev/kotori_v2_v5-e15.ckpt",
            "vits_weights_path": "SoVITS_weights_v5dev/kotori_v2_v5_e4_s152_l32.pth",
            "cnhuhbert_base_path": "GPT_SoVITS/pretrained_models/chinese-hubert-base",
            "bert_base_path": "GPT_SoVITS/pretrained_models/chinese-roberta-wwm-ext-large",
        }
    }
    tts = TTS(TTS_Config(cfg_dict))

    kept = 0
    dropped = 0
    manifest = []
    # Balanced selection: keep up to 26 JA-daily (already done), 22 JA-gentle, 18 JA-playful, 10 JA-tease, 16 ZH
    caps = {
        ("daily", "all_ja"): 26,
        ("gentle", "all_ja"): 22,
        ("playful", "all_ja"): 18,
        ("tease", "all_ja"): 10,
        ("daily", "all_zh"): 5,
        ("gentle", "all_zh"): 6,
        ("playful", "all_zh"): 4,
        ("tease", "all_zh"): 2,
    }
    counts = {}

    for i, (style, lang, text) in enumerate(CORPUS, 1):
        key = (style, lang)
        if counts.get(key, 0) >= caps.get(key, 999):
            continue
        counts[key] = counts.get(key, 0) + 1
        fname = f"syn_{i:03d}_{style}_{lang}.wav"
        out_path = os.path.join(OUT_DIR, fname)
        if os.path.exists(out_path) and os.path.getsize(out_path) > 40000:
            info = sf.info(out_path)
            total_dur += info.duration
            kept += 1
            continue

        ref_wav, ref_text = REFS[style]
        cfg_rate = 0.85 if lang == "all_ja" else 0.78
        temp = 0.72 if style != "playful" else 0.70

        ok = False
        for attempt in range(2):
            seed = 1000 + i * 17 + attempt * 997
            inputs = {
                "text": text,
                "text_lang": lang,
                "ref_audio_path": ref_wav,
                "prompt_text": ref_text,
                "prompt_lang": "all_ja",
                "top_k": 10,
                "top_p": 0.82,
                "temperature": temp,
                "text_split_method": "cut0",
                "batch_size": 1,
                "speed_factor": 1.0,
                "seed": seed,
                "sample_steps": 32,
                "cfg_rate": cfg_rate,
                "use_cuda_graph": True,
                "parallel_infer": True,
                "repetition_penalty": 1.35,
            }
            try:
                sr, audio = next(tts.run(inputs))
                if isinstance(audio, np.ndarray) and audio.dtype == np.int16:
                    audio_f = audio.astype(np.float32) / 32768.0
                else:
                    audio_f = np.asarray(audio, dtype=np.float32)
                dur, rms, peak = save_clean_48k(audio_f, sr, out_path)
                if 2.0 <= dur <= 22.0 and rms >= 0.015:
                    total_dur += dur
                    kept += 1
                    ok = True
                    manifest.append({"file": fname, "style": style, "lang": lang, "dur": round(dur, 2), "rms": round(rms, 4)})
                    if i % 10 == 0 or i <= 3 or i == len(CORPUS):
                        elapsed = time.perf_counter() - t_start
                        print(f"[{i}/{len(CORPUS)}] {fname} dur={dur:.2f}s rms={rms:.4f} | total={total_dur:.1f}s ({total_dur/60:.2f}m) | elapsed={elapsed:.0f}s", flush=True)
                    break
                else:
                    if os.path.exists(out_path):
                        os.remove(out_path)
            except Exception as e:
                print(f"[WARN] {fname} attempt {attempt} failed: {e}", flush=True)
        if not ok:
            dropped += 1
            print(f"[DROP] {fname}", flush=True)

    summary = {
        "kept_synthetic": kept,
        "dropped_synthetic": dropped,
        "total_duration_sec": round(total_dur, 2),
        "total_duration_min": round(total_dur / 60.0, 2),
        "out_dir": OUT_DIR,
    }
    with open(os.path.join(os.path.dirname(OUT_DIR), "dataset_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print("=== DATASET GENERATION COMPLETE ===", flush=True)
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
