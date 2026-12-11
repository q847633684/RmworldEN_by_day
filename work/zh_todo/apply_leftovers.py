import os, re, sys, io
import xml.etree.ElementTree as ET

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = r"C:\Program Files (x86)\Steam\steamapps\common\RimWorld\Mods\Vanilla-Expanded-ZH"
APPLY = "--apply" in sys.argv

ANOM = "1.7/Vanilla Anomaly Expanded - Insanity/Languages/ChineseSimplified/DefInjected/StatDef/Stats.xml"
JUNK = "1.7/Vanilla Ideology Expanded - Memes and Structures/Languages/ChineseSimplified/DefInjected/ThoughtDef/Precepts_Junk.xml"
MOOD = "1.7/Vanilla Ideology Expanded - Memes and Structures/Languages/ChineseSimplified/DefInjected/ThoughtDef/Precepts_Mood.xml"
PERM = "1.7/Vanilla Ideology Expanded - Memes and Structures/Languages/ChineseSimplified/DefInjected/ThoughtDef/Precepts_PermanentBases.xml"
PSY = "1.7/Vanilla Psycasts Expanded/Languages/ChineseSimplified/DefInjected/ThoughtDef/Thoughts.xml"
TVTE = "1.7/Vanilla Traits Expanded/Languages/ChineseSimplified/DefInjected/ThoughtDef/Thoughts_Memory_Misc.xml"
ARCH = "1.7/Vanilla Furniture Expanded - Architect/Languages/ChineseSimplified/DefInjected/DesignatorDropdownGroupDef/Terrain_Floors_Royalty.xml"
TRADE = "1.7/Vanilla Ideology Expanded - Memes and Structures/Languages/ChineseSimplified/DefInjected/ThoughtDef/Thoughts_TradingFair.xml"
MORPH = "1.7/Vanilla Races Expanded - Lycanthrope/Languages/ChineseSimplified/DefInjected/GeneCategoryDef/GeneCategoryDefs.xml"
NUZ = "1.7/Vanilla Traits Expanded/Languages/ChineseSimplified/DefInjected/ThoughtDef/Thoughts_Memory_Animals.xml"
WD = "1.7/Vanilla Storytellers Expanded - Winston Waves/Languages/ChineseSimplified/DefInjected/VSEWW.RewardDef/"
EXC = WD + "ExcellentRewards.xml"
GOOD = WD + "GoodRewards.xml"
LEG = WD + "LegendaryRewards.xml"
NOR = WD + "NormalRewards.xml"
POOR = WD + "PoorRewards.xml"
SANTA = "1.7/Vanilla Christmas Expanded/Languages/ChineseSimplified/DefInjected/QuestScriptDef/Script_SantaAerodrone.xml"
VEN = "1.7/Vanilla Factions Expanded - Insectoids 2/Languages/ChineseSimplified/DefInjected/ThingDef/Races_Venomite.xml"
LAB = "1.7/Vanilla Furniture Expanded - Props and Decor/Mods/Genetics/Languages/ChineseSimplified/DefInjected/ThingDef/Buildings_Genetics.xml"
ANCL = "1.7/Vanilla Furniture Expanded - Props and Decor/Mods/Ideology/Languages/ChineseSimplified/DefInjected/ThingDef/Buildings_Ideology.xml"
HEMO = "1.7/Vanilla Psycasts Expanded - Hemosage/Languages/ChineseSimplified/DefInjected/VEF.Abilities.AbilityDef/Hemosage.xml"
SKILL = "1.7/Vanilla Skills Expanded/Languages/ChineseSimplified/Keyed/Misc.xml"

# (file, tag, new_value) -> full replacement of the element's text
FULL = [
    (ANOM, "VAEI_SanityGainPerDay.description", "此人每天恢复的理智值。"),
    (JUNK, "VME_Junk_Beautiful.stages.6.label", "少量垃圾"),
    (JUNK, "VME_Junk_Preferred.stages.6.label", "少量垃圾"),
    (MOOD, "VME_Mood_DictatedByStars.stages.6.label", "星象对我不利"),
    (PERM, "VME_PermanentBases_Despised.stages.6.label", "渴望流浪（严重——已停留 50 天）"),
    (PSY, "VPE_Bliss.stages.6.label", "极乐"),
    (TVTE, "VTE_AnimalsInColony.stages.6.label", "殖民地有一些动物"),
    (ARCH, "VFEArch_WoolCarpet.label", "毛绒地毯"),
    (TRADE, "VME_UnexcitingTradingFair.stages.0.description", "那次贸易展会枯燥乏味。虽然有几桩令人兴奋的买卖，但大部分都是些无聊的商业会谈。"),
    (MORPH, "VRE_Morphs.label", "变身"),
    (NUZ, "VTE_NuzzledHater.stages.0.label", "被亲昵依偎"),
    # Winston Waves: 棋子 / 典当加盟 -> 殖民者
    (EXC, "VSEWW_ExcellentPawnJoins.description", "一组 5 个拥有至少 175 战斗点的殖民者加入殖民地"),
    (EXC, "VSEWW_ExcellentPawnJoins.label", "殖民者加入"),
    (GOOD, "VSEWW_GoodPawnJoins.description", "一组价值至少 100 点、最多 175 点战斗点的 3 个殖民者加入殖民地"),
    (GOOD, "VSEWW_GoodPawnJoins.label", "殖民者加入"),
    (LEG, "VSEWW_MassHeal.description", "立即治愈玩家控制下所有殖民者的所有伤口"),
    (LEG, "VSEWW_MercenaryJoins.label", "殖民者加入"),
    (LEG, "VSEWW_MercenaryJoins.description", "一组 5 名雇佣兵殖民者加入"),
    (NOR, "VSEWW_NormalPawnJoins.label", "殖民者加入"),
    (NOR, "VSEWW_NormalPawnJoins.description", "一个价值最少 50 点、最多 125 点战斗点的殖民者加入殖民地"),
    (POOR, "VSEWW_PoorPawnJoins.label", "殖民者加入"),
    (POOR, "VSEWW_PoorPawnJoins.description", "一个价值高达 50 点战斗点的殖民者加入殖民地"),
    # mixed-language half translations (full sentences)
    (SANTA, "VCE_SantaAerodrone.questDescriptionRules.rulesStrings.0",
     "questDescription-&gt;一架节日无人机在轨道上被发现，载有一批礼物。你已获得使其改变航向的手段，可让它在[map_definite]坠毁。\\n\\n坠毁时，无人机会将大量礼物抛洒到空中，散落在整个区域。请趁礼物被丢失或损毁前迅速收集。[raidsDescription]\\n\\n无人机的残骸将在[destroyDelayTicks_duration]后自毁，不留下任何残余。"),
    (LAB, "VFEPD_LabLockerBank.description", "一排古老、生锈的储物柜。所有柜门都已被强行撬开，里面没有留下任何值钱的东西。"),
    (ANCL, "VFEPD_AncientLockerBank.description", "一排古老、生锈的储物柜。所有柜门都已被强行撬开，里面没有留下任何值钱的东西。"),
    (HEMO, "VPEH_WordofOffering.description", "说服目标向施法者献出血液。可用于访客，甚至战斗中也可使用。"),
    (SKILL, "VSE.StatMultiplierDesc",
     "我们的平衡性太简单了吗？太难了吗？去Reddit上吐槽吧！呃……我的意思是，用这个滑块改变它！专长对属性的影响将乘以此数值，因此 0.1 会让专长变得极其微弱，而 5 则会让它们变得强得离谱。"),
]

# (file, tag, old_substring, new_substring) -> replace only part of the element's text
SUB = [
    (VEN, "VFEI2_Venomite.description",
     " It is quite slow in open terrain.", "在开阔地形中移动相当缓慢。"),
]


def elem_re(tag):
    t = re.escape(tag)
    return re.compile(r"(<%s>)(.*?)(</%s>)" % (t, t), re.S)


def main():
    by_file = {}
    for f, tag, new in FULL:
        by_file.setdefault(f, []).append(("full", tag, new))
    for f, tag, old, new in SUB:
        by_file.setdefault(f, []).append(("sub", tag, (old, new)))

    errors = 0
    for f, ops in by_file.items():
        path = os.path.join(ROOT, *f.split("/"))
        raw = open(path, "rb").read()
        bom = raw.startswith(b"\xef\xbb\xbf")
        text = raw.decode("utf-8-sig")
        for kind, tag, arg in ops:
            rx = elem_re(tag)
            ms = list(rx.finditer(text))
            if len(ms) != 1:
                print("COUNT", len(ms), os.path.basename(f), tag)
                errors += 1
                continue
            m = ms[0]
            if kind == "full":
                new_inner = arg
            else:
                old, new = arg
                if old not in m.group(2):
                    print("SUB-NOT-FOUND", tag, repr(m.group(2)[:120]))
                    errors += 1
                    continue
                new_inner = m.group(2).replace(old, new)
            text = text[:m.start()] + m.group(1) + new_inner + m.group(3) + text[m.end():]
            print("OK", os.path.basename(f), tag, "->", new_inner[:50])
        if APPLY and errors == 0:
            ET.fromstring(text.encode("utf-8"))
            data = text.encode("utf-8")
            if bom:
                data = b"\xef\xbb\xbf" + data
            open(path, "wb").write(data)
    print("errors:", errors, "APPLY" if APPLY else "DRY")


if __name__ == "__main__":
    main()
