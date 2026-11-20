"""Preserve a clearly headed skills section verbatim when OCR provides one."""
import re

SKILLS = re.compile(r'^\s*(?:#{1,6}\s*)?(?:\*\*)?(?:专业技能|个人技能|个人技术栈|技术栈|技术能力|技能清单|技术技能|技能|Technical Skills|Skills)(?:\*\*)?\s*[:：]?\s*$', re.I)
END = re.compile(r'^\s*(?:#{1,6}\s*)?(?:\*\*)?(?:教育(?:背景|经历)?|工作(?:经历|经验)?|实习(?:经历|经验)?|项目(?:经历|经验|实践)?|开源(?:经历|贡献)?|自我评价|获奖(?:经历|情况)?|荣誉(?:奖项)?|证书|Education|Experience|Projects|Work Experience|Internships)(?:\*\*)?\s*[:：]?\s*$', re.I)


def skills_original(source):
    lines=source.splitlines(keepends=True);start=None
    for i,line in enumerate(lines):
        if start is None:
            if SKILLS.fullmatch(line.strip()):start=i+1
        elif END.fullmatch(line.strip()):
            return ''.join(lines[start:i]).strip()
    return ''.join(lines[start:]).strip() if start is not None else None
