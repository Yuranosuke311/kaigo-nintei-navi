"""申請書の下書きと「次にやること」を、聞き取りの状態からルールで組み立てる。

ここでは Gemini を使わない。手続きの順番や日付の目安は、決まりごとから機械的に出す。
日付はすべて目安で、土日は避けるが祝日は考えない。
"""

from datetime import UTC, date, datetime, timedelta, timezone
from urllib.parse import urlencode

from app.navigator import CHOICE_UNDECIDED, age_on
from app.schema import (
    FIELDS,
    SECTIONS,
    CalendarEvent,
    DraftRow,
    DraftSection,
    NaviState,
    NextStep,
    PlanResponse,
)

JST = timezone(timedelta(hours=9))
EVENT_FOOTER = "要介護認定の申請準備ナビで作成した予定です。日付は目安です。"


def today_jst() -> date:
    """日本時間の今日を返す。"""
    return datetime.now(JST).date()


def business_day(start: date, n: int) -> date:
    """Start から n 営業日後（土日を除く）の日付を返す。"""
    d = start
    count = 0
    while count < n:
        d += timedelta(days=1)
        if d.weekday() < 5:
            count += 1
    return d


def weekday_on_or_after(d: date) -> date:
    """D が土日なら次の月曜日を返す。"""
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def _value(state: NaviState, key: str, default: str = "") -> str:
    """状態から値を取り出す。"""
    item = state.fields.get(key)
    return item.value if item else default


def build_draft(state: NaviState) -> tuple[list[DraftSection], list[str]]:
    """申請書の下書きを区分ごとに作る。

    Args:
        state: 聞き取りの状態。

    Returns:
        下書きの区分の一覧と、未確認の項目名の一覧。
    """
    sections: list[DraftSection] = []
    missing: list[str] = []
    for title in SECTIONS:
        rows: list[DraftRow] = []
        for f in (x for x in FIELDS if x.section == title):
            item = state.fields.get(f.key)
            if f.key == "my_number":
                rows.append(
                    DraftRow(
                        key=f.key,
                        label=f.label,
                        value="窓口で本人の書類を見て記入",
                        status="counter",
                        hint="このナビでは個人番号を扱いません",
                    )
                )
            elif item is None:
                missing.append(f.label)
                rows.append(DraftRow(key=f.key, label=f.label, value="", status="missing", hint=f.hint))
            elif item.source.type == "rule" and item.value == "記入不要":
                rows.append(
                    DraftRow(key=f.key, label=f.label, value=item.value, status="not_required", source=item.source)
                )
            else:
                rows.append(DraftRow(key=f.key, label=f.label, value=item.value, status="filled", source=item.source))
        sections.append(DraftSection(title=title, rows=rows))
    return sections, missing


def gcal_url(event: CalendarEvent) -> str:
    """Google Calendar の予定作成画面を開く URL を作る。

    個人情報を URL に載せないよう、予定の文面には氏名や番号を入れない。

    Args:
        event: 予定。

    Returns:
        calendar.google.com の予定作成 URL。
    """
    d = date.fromisoformat(event.date)
    if event.start_time:
        start = f"{d:%Y%m%d}T{event.start_time.replace(':', '')}00"
        end = f"{d:%Y%m%d}T{(event.end_time or event.start_time).replace(':', '')}00"
        dates = f"{start}/{end}"
    else:
        dates = f"{d:%Y%m%d}/{d + timedelta(days=1):%Y%m%d}"
    params = {
        "action": "TEMPLATE",
        "text": event.title,
        "dates": dates,
        "details": event.details,
        "ctz": "Asia/Tokyo",
    }
    return "https://calendar.google.com/calendar/render?" + urlencode(params, safe="/")


def _event(title: str, d: date, details: str, start: str = "", end: str = "", tentative: bool = False) -> CalendarEvent:
    """予定を作り、Google Calendar の URL を付ける。"""
    ev = CalendarEvent(
        title=title,
        date=d.isoformat(),
        start_time=start,
        end_time=end,
        details=f"{details}\n\n{EVENT_FOOTER}",
        tentative=tentative,
    )
    ev.gcal_url = gcal_url(ev)
    return ev


def build_steps(state: NaviState, today: date, missing: list[str]) -> list[NextStep]:
    """次にやることを、期限の目安つきで並べる。

    Args:
        state: 聞き取りの状態。
        today: 基準日。
        missing: 未確認の項目名。

    Returns:
        次にやることの一覧（上から順に取り組む）。
    """
    steps: list[NextStep] = []
    d1 = business_day(today, 1)
    d2 = business_day(today, 2)
    d_submit = business_day(today, 3)
    insurer = _value(state, "insurer", "お住まいの市区町村")
    hospital = _value(state, "hospital_name")
    in_hospital = "入院" in _value(state, "current_status") or bool(hospital)

    steps.append(
        NextStep(
            step_id="houkatsu",
            title="地域包括支援センターに電話で相談する",
            who="申請者",
            why=(
                "介護の困りごとを無料で相談できる公的な窓口です。申請の代行も頼めます。"
                "担当のセンターはご本人の住所で決まるので、市区町村のサイトで探すか、介護保険の窓口で聞きます。"
            ),
            due=f"{d1:%m月%d日}まで",
            items=[
                "伝えること：いまの状況、入院先、退院予定日、主治医の候補",
                "この下書きを手元に置いて話す",
            ],
            event=_event(
                "地域包括支援センターに相談の電話",
                d1,
                "要介護認定の申請と、退院後の生活について相談する。",
                "10:00",
                "10:30",
            ),
        )
    )
    if in_hospital:
        steps.append(
            NextStep(
                step_id="hospital",
                title=f"{hospital or '入院先'}の地域連携室（医療ソーシャルワーカー）に相談する",
                who="申請者",
                why="入院中でも申請できることが多く、退院に向けた準備を病院と一緒に進められます。",
                due=f"{d1:%m月%d日}まで",
                items=["退院予定日と、退院後の暮らし方の希望を伝える", "認定調査を病院で受けられるか聞く"],
                event=_event(
                    "入院先の地域連携室に相談",
                    d1,
                    "退院後の生活と、介護保険の申請について相談する。",
                    "14:00",
                    "14:30",
                ),
            )
        )
    choice = _value(state, "doctor_choice")
    clinic = _value(state, "clinic_name")
    if not choice or choice == CHOICE_UNDECIDED:
        steps.append(
            NextStep(
                step_id="doctor",
                title="主治医意見書を頼む医師を決める",
                who="申請者",
                why="申請書に主治医の名前と医療機関を書きます。入院先の相談員や地域包括支援センターに相談して決められます。",
                due=f"{d2:%m月%d日}まで",
                event=_event("主治医意見書を頼む医師を決める", d2, "入院先の相談員や地域包括支援センターに相談する。"),
            )
        )
    else:
        note = []
        last = _value(state, "last_visit")
        if last:
            try:
                months = (today - date.fromisoformat(last)).days // 30
            except ValueError:
                months = 0
            if months >= 6:
                note.append(f"最後の受診から約{months}か月たっています。意見書を書けるか、先に確認しましょう")
        steps.append(
            NextStep(
                step_id="doctor",
                title=f"主治医（{clinic or choice}）に、申請することを伝える",
                who="申請者",
                why=(
                    "意見書は申請のあとに市区町村から医師へ依頼されます。"
                    "事前に伝えておくと、依頼が届いたときに書いてもらいやすくなります。"
                ),
                due=f"{d2:%m月%d日}まで",
                items=["入院中であること、退院予定日を伝える", *note],
                event=_event("主治医に要介護認定の申請を伝える", d2, "電話か受診のときに伝える。", "12:30", "12:45"),
            )
        )
    if missing:
        steps.append(
            NextStep(
                step_id="missing",
                title="未確認の項目を確かめる",
                who="申請者",
                why="空欄のままでも窓口で相談できますが、そろっていると手続きが早く進みます。",
                due=f"{d_submit:%m月%d日}まで",
                items=missing,
            )
        )
    items = [
        "申請書（市区町村の様式。窓口・サイトで入手。この下書きから書き写す）",
        "介護保険被保険者証",
        "届け出る人の本人確認書類",
        "ご本人の個人番号がわかるもの",
        "代理で出すときに必要なもの（委任状など）は市区町村の案内で確認",
    ]
    age = age_on(_value(state, "birthdate"), today)
    if age is not None and 40 <= age <= 64:
        items.append("医療保険の資格確認書など（40〜64歳の方）")
    steps.append(
        NextStep(
            step_id="submit",
            title=f"{insurer}の介護保険の窓口に申請書を出す",
            who="申請者（地域包括支援センターに代行を頼むこともできます）",
            why="認定の効力は申請した日にさかのぼります。退院より前に出しておくと、退院後の準備に間に合いやすくなります。",
            due=f"{d_submit:%m月%d日}ごろ",
            items=items,
            event=_event(
                "要介護認定の申請書を出す", d_submit, "持ち物：申請書、介護保険被保険者証、本人確認書類など。"
            ),
        )
    )
    d_survey = weekday_on_or_after(d_submit + timedelta(days=10))
    steps.append(
        NextStep(
            step_id="survey",
            title="認定調査に立ち会う（日程は市区町村から連絡が来ます）",
            who="申請者（ご本人の普段の様子を知る家族）",
            why="調査員がご本人に会って心身の状態を聞き取ります。入院中は病院で行うこともあります。日付は目安です。",
            due=f"{d_survey:%m月%d日}ごろ（目安）",
            items=["普段の困りごとをメモしておく（本人の前で言いにくいことはメモで渡す）"],
            event=_event(
                "（仮）要介護認定の認定調査",
                d_survey,
                "日程は市区町村から連絡が来る。この日付は目安。",
                tentative=True,
            ),
        )
    )
    d_result = weekday_on_or_after(d_submit + timedelta(days=30))
    steps.append(
        NextStep(
            step_id="result",
            title="認定結果の通知を受け取る",
            who="ご本人あて（郵送）",
            why="結果は原則として申請から30日以内に通知されます。その後のサービスの相談はケアマネジャーや地域包括支援センターと進めます。",
            due=f"{d_result:%m月%d日}ごろ（目安）",
            event=_event("（目安）要介護認定の結果通知", d_result, "原則、申請から30日以内に届く。", tentative=True),
        )
    )
    steps.append(
        NextStep(
            step_id="work",
            title="勤務先の介護休暇・介護休業の制度を確かめる",
            who="申請者",
            why="介護休暇は対象家族1人につき年5日まで取れます（育児・介護休業法）。認定調査の立ち会いや付き添いに使えます。",
            due="認定調査の日程が決まる前",
            items=["就業規則か人事に確認する"],
        )
    )
    return steps


def build_plan(state: NaviState, today: date) -> PlanResponse:
    """下書き・次にやること・予定をまとめて作る。

    Args:
        state: 聞き取りの状態。
        today: 基準日。

    Returns:
        画面に出す計画。
    """
    sections, missing = build_draft(state)
    steps = build_steps(state, today, missing)
    events = [s.event for s in steps if s.event is not None]
    discharge = _value(state, "discharge_date")
    try:
        d_discharge = date.fromisoformat(discharge)
    except ValueError:
        d_discharge = None
    if d_discharge is not None:
        events.append(_event("（予定）退院日", d_discharge, "病院から伝えられた予定日。", tentative=True))
    events.sort(key=lambda e: (e.date, e.start_time or "99"))
    return PlanResponse(
        sections=sections,
        steps=steps,
        events=events,
        missing_labels=missing,
        generated_on=today.isoformat(),
    )


def _ics_escape(text: str) -> str:
    """ICalendar のテキスト値をエスケープする。"""
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def build_ics(events: list[CalendarEvent], stamp: datetime | None = None) -> str:
    """予定を iCalendar（.ics）形式にする。Google Calendar に読み込める。

    Args:
        events: 予定の一覧。
        stamp: 作成日時（テスト用。省略時は現在時刻）。

    Returns:
        .ics の本文（改行は CRLF）。
    """
    now = (stamp or datetime.now(UTC)).astimezone(UTC)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//kaigo-nintei-navi//demo//JA",
        "CALSCALE:GREGORIAN",
    ]
    for i, ev in enumerate(events):
        d = date.fromisoformat(ev.date)
        lines += ["BEGIN:VEVENT", f"UID:{d:%Y%m%d}-{i}@kaigo-nintei-navi", f"DTSTAMP:{now:%Y%m%dT%H%M%SZ}"]
        if ev.start_time:
            h, m = (int(x) for x in ev.start_time.split(":"))
            start = datetime(d.year, d.month, d.day, h, m, tzinfo=JST).astimezone(UTC)
            eh, em = (int(x) for x in (ev.end_time or ev.start_time).split(":"))
            end = datetime(d.year, d.month, d.day, eh, em, tzinfo=JST).astimezone(UTC)
            lines += [f"DTSTART:{start:%Y%m%dT%H%M%SZ}", f"DTEND:{end:%Y%m%dT%H%M%SZ}"]
        else:
            lines += [f"DTSTART;VALUE=DATE:{d:%Y%m%d}", f"DTEND;VALUE=DATE:{d + timedelta(days=1):%Y%m%d}"]
        lines += [
            f"SUMMARY:{_ics_escape(ev.title)}",
            f"DESCRIPTION:{_ics_escape(ev.details)}",
            f"STATUS:{'TENTATIVE' if ev.tentative else 'CONFIRMED'}",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
