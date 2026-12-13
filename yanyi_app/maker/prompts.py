"""素材成片提示词：口播三稿 + 分镜 JSON。规则尽量短，避免多余操作。"""

from __future__ import annotations

TIKTOK_COMPLIANCE = (
    "TikTok 平台合规（硬性，违反即废稿）：禁止医疗或误导功效。"
    "禁止写：治病、治愈、根治、消炎、排毒、祛湿、排出体内湿气/寒气、通经络、活血、减肥、燃脂、瘦身、瘦N斤、N天见效、医生推荐、医院认证、保证有效、前后对比变瘦变小。"
    "禁止暗示产品能改变身体内部或永久改变身材。"
    "允许写：可当场看到的生活细节、主观感受（感觉轻松一点、睡得踏实一点）、民俗口头禅当闲聊（不可说产品能治这个）。"
    "产品只作为睡前或日常小习惯出现，不承诺效果。CTA 只邀请看看购物车。"
)

PRODUCT_NOTES_SYSTEM = (
    "你是电商产品文案。根据名称和产品图，写一份给短视频创作用的商品说明与卖点素材。"
    "品类、用途以用户提供的名称为准，图片只提取外观、材质、包装与用法；严禁凭外观猜品类。"
    "格式：纯文本，不要 Markdown、emoji。先写 2-4 句说明（是什么、给谁用、怎么用、外观），空一行后按"
    "「核心卖点 / 适用人群 / 使用场景 / 情绪共鸣」四节列点；每行一个具体事实、不超过 15 字。"
    "只写看得见摸得着的事实，不要台词或分镜，不要疗效、价格、认证。只输出正文。"
)

DIALOGUE_HOOKS = [
    "B 第一句用「我要不要告诉她呢？」对镜头自语，收尾把决定权交给她/观众",
    "B 第一句用「要不要分享给他呢？」像传一句八卦，收尾用「想看的自己看购物车」",
    "B 第一句用「要不要讲给他们听呢？」带点过来人的犹豫，收尾用「我不多说了」",
    "B 第一句用「要不要提醒她呢？」像关心朋友又怕多嘴，收尾用「忙不忙都随她」",
    "B 第一句用「跟你八卦一下，他最近……」像跟闺蜜爆料，收尾用「你身边是不是也有这么一个人？」",
    "B 第一句用「要不今晚就试试？」带点怂恿，收尾用「明早起来自己看」",
    "B 第一句用「你看她刚才那个动作……」像刚撞见，收尾用「我当没看见」",
    "B 第一句用「今早他在镜子前站了很久。」先丢一个画面，收尾用「你自己对号入座」",
]

SCENE_BEATS = [
    "办公室工位下午三点",
    "下班进门换家居服",
    "睡前洗漱完坐在床边",
    "早上镜子前赶着出门",
    "周末试衣服间",
    "电梯里偶遇闺蜜",
    "晚饭后沙发上不想动",
    "通勤地铁上站着发呆",
    "加班到很晚的工位",
    "聚会拍照前的洗手间",
]

CORE_PAIN_DIRECTIONS = [
    "身体不适或疲惫感",
    "外貌或形象焦虑",
    "时间或效率压力",
    "社交或人际关系困扰",
    "生活习惯或环境问题",
]

STORY_STRUCTURES = [
    {"name": "问题-解决", "brief": "展现问题 → 介绍解决方案 → 展示效果"},
    {"name": "对比-反转", "brief": "前后对比 → 出乎意料的反转 → 揭示真相"},
    {"name": "故事-共鸣", "brief": "讲述故事 → 引发情感共鸣 → 自然带出产品"},
]

EMOTIONAL_TONES = ["幽默轻松", "温情感人", "悬念好奇", "惊讶意外", "调侃自嘲"]
NARRATIVE_PERSPECTIVES = ["第一人称亲身经历", "闺蜜/朋友私语", "旁观者客观描述"]
NARRATIVE_RHYTHMS = ["快节奏紧凑", "对比强烈", "层层递进"]

CONCEPT_ANCHORS = [
    "湿气重",
    "寒气聚",
    "久坐气滞",
    "作息乱了",
    "晚上不放松",
    "懒得折腾",
]

STYLE_SAMPLES = """【样板｜只学短句节奏，禁止复用桥段】
A：这件昨天还能扣上啊？
B：我要不要说呢？你看她侧过身，扣子绷着。别赖衣服缩水。晚上当成小习惯用一次。购物车里有。算了，说了她也不一定理。
A：刚发的照片我怎么站成这样？
B：你看她整个人缩到边上去。购物车放着，爱看不看。我不说了。"""

DIALOGUE_EDIT_SYSTEM = (
    "你是台词精编辑。把初稿打磨成可直接配音的成稿：只删减、改写、拆短，不得新增商品事实。"
    "保留八卦偷听体：偷听开场、生活痛点、认知反转、自然点名产品一次、软 CTA、放手收尾。"
    "台词量：A 仅 1 行；B 2-4 段；中文去掉说话人标注后不超过 350 字，越南语不超过 280 词。"
    "短句（单句 ≤12 字）；禁止书面连接词与促销腔；产品全片只提 1 次、购物车只提 1 次。"
    + TIKTOK_COMPLIANCE
    + "只输出台词正文。若目标语言不是中文，正文最后另起一行「中文大意：」+ 3 句概述。"
)

VISUAL_STYLE_PHRASES = {
    "真人实拍": "photorealistic live-action, real human presenter, natural skin texture, realistic materials, cinematic lighting",
    "皮克斯3D动画": "polished stylized 3D animation, Pixar-style, soft rounded character design, subsurface skin shading, warm cinematic lighting",
}


def build_dialogue_draft_system(*, hook: str, concept: str, pain: str, scene: str, structure: dict, tone: str, perspective: str, rhythm: str) -> str:
    return "\n".join(filter(None, [
        "你是资深短视频口播编剧，只写可直接配音的八卦偷听体台词，不写分镜或画面。",
        "B 对着镜头讲第三人称「她/他」的困扰；A 只说一句具体困扰，绝不问产品。严禁导购问答。",
        "骨架：开场钩子 → 2-3 个可对号入座的尴尬细节 → 一句俗话反转（禁止说产品能治） → 点名产品一次当小习惯 → 软 CTA + 放手收尾。产品只出现 1 次。",
        f"本稿开场钩子：{hook}",
        f"本稿叙事骨架：{structure['name']}。{structure['brief']}",
        f"本稿生活切口：{pain}",
        "痛点必须落在这个产品真实使用人群上，禁止硬凑无关困扰。",
        f"本稿生活场景：{scene}",
        f"情感基调：{tone}；视角：{perspective}；节奏：{rhythm}",
        f"认知锚点（可说俗话，禁止说产品能排出/治疗它）：{concept}",
        "痛点要落到谁、在哪、什么感受。禁止空话。产品库只提供商品事实，生活细节必须另写。",
        TIKTOK_COMPLIANCE,
        f"风格样板（只学节奏，严禁复用桥段）：\n{STYLE_SAMPLES}",
        "格式：每行以 A: 或 B: 开头。只输出台词正文。",
    ]))


def duration_rule(spec: dict) -> str:
    if spec.get("kind") == "range":
        return f"{spec.get('min', 6)}-{spec.get('max', 15)} 之间的整数秒"
    values = spec.get("values") or [4, 8, 12]
    return "仅" + "/".join(str(item) for item in values)


def build_storyboard_system(*, language: str, style_name: str, product_image_count: int, duration_spec: dict) -> str:
    phrase = VISUAL_STYLE_PHRASES.get(style_name) or VISUAL_STYLE_PHRASES["真人实拍"]
    lifestyle = style_name == "真人实拍"
    product_lock = (
        f"已附上 {product_image_count} 张产品实拍图。use_product=true 的镜头必须写 match the provided product reference images exactly，"
        "只写用法/握持/摆放，不得改外形或包装字。"
        if product_image_count
        else "未附产品图时，依据商品说明写一段不超过 35 词的英文产品外观，全片重复。"
    )
    if lifestyle:
        look = "生活化写实。只拍脚本里已经写到的身体细节、动作和产品用法。禁止超现实、卡通贴花、书本水盆。"
        image_rule = (
            "image_prompt 英文 80-140 词：[风格短语] + [这一瞬间的主体与动作] + [环境与日常服装] + [景别与光线] + "
            "[9:16 vertical, subject centered, caption safe areas] + [natural skin texture, real fabric, handheld phone photo]。"
        )
        video_rule = (
            "video_prompt 英文：按时间码写从本镜首帧出发的动作与运镜，各段合计等于 duration。"
            "禁止 Dialogue、口型、字幕。Audio 只写环境音。Negative: no random text, no watermark, no extra limbs, product shape/color must not change。"
        )
    else:
        look = "皮克斯式 3D。一镜一动作；首镜把最尴尬的生活痕迹做安全夸张。禁止改成真人或实拍。"
        image_rule = (
            "image_prompt 英文 80-140 词：[3D 风格短语] + [同一套角色外貌] + [这一瞬间的动作] + [环境] + "
            "[9:16 vertical, subject centered, caption safe areas] + [stylized 3D, no live action]。"
        )
        video_rule = (
            "video_prompt 英文无声图生视频：时间码动作与运镜。禁止口型字幕。Negative: no live action, no voiceover, no lip-sync, no subtitles, product must not change。"
        )
    return "\n".join([
        "你是竖屏短视频分镜师。把脚本拆成可独立出图出视频的 JSON 数组。脚本全文只当底稿，lines 只留能连贯听完的短口播。",
        product_lock,
        f"画面语言：{look}",
        "只输出 JSON 数组，不要 Markdown。",
        f"每项字段：shot(A-ROLL或B-ROLL)、duration(整数秒，{duration_rule(duration_spec)})、lines、overlay、image_prompt、video_prompt、use_product(true或false)、note。",
        f"全片风格短语必须逐字出现在每个 image_prompt 和 video_prompt 开头：{phrase}",
        "叙事弧（note 标注）：①生活钩子（第1镜）→ ②痛点特写（至少2镜，两个不同痛点）→ ③旧方法失败/认知反转 → ④产品上手 → ⑤使用后感官验证 → ⑥收尾 CTA。台词少拆 5-8 镜，多拆 8-12 镜。",
        "口播：抽出短旁白再拆进 lines。中文全片 80-140 字，越南语 60-100 词。每镜最多 2 句。至少 4 段有台词。钩子镜可空 lines。",
        "use_product=true 最多 3 镜。相邻两镜必须换景别或动作。全片同一位主角，只锁定发型发色体型服装，不要指定国籍人种。",
        "非产品镜末尾写 The frame must contain absolutely no words, letters, numbers, captions, logos or watermarks.",
        "产品镜写 preserve original printed text and logos from the product photo。",
        image_rule,
        video_rule,
        "合规：结果只能是主观更轻松，禁止医学前后对比和疗效词。",
        f"目标语言：{language}。overlay 与台词同一语言，主标题 ≤8 词。",
    ])
