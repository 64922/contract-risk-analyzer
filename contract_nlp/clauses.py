"""独立识别关键条款，保留同段多标签及条款内的要素。"""

from collections.abc import Mapping
import re

from contract_corpus.annotation import CLAUSE_LABELS

RECALL_FLOOR = 0.65
RECALL_TARGET = 0.8


def line_segments(text):
    """按换行产生非空段落，裁剪两端空白并保留全局左闭右开位置。"""
    segments = []
    for match in re.finditer(r"[^\r\n]+", text):
        raw = match.group()
        trimmed = raw.strip()
        if trimmed:
            start = match.start() + len(raw) - len(raw.lstrip())
            segments.append((start, start + len(trimmed), trimmed))
    return segments


def identify_clauses(text, classify, entities=()):
    """仅凭原文按换行分段，裁剪两端空白并保留全局位置。"""
    segments = line_segments(text)
    if not segments:
        return []
    result = []
    for (start, end, segment), labels in zip(segments, classify([row[2] for row in segments]), strict=True):
        if set(labels) - set(CLAUSE_LABELS):
            raise ValueError("包含未知条款类别")
        if labels:
            result.append({
                "start": start, "end": end, "text": segment,
                "labels": [label for label in CLAUSE_LABELS if label in labels],
                "sources": {label: labels[label] for label in CLAUSE_LABELS if label in labels}
                if isinstance(labels, Mapping) else {},
                "entities": [entity for entity in entities if start <= entity["start"] < entity["end"] <= end],
            })
    return result


def score_clauses(documents, label=None):
    """仅将位置完全一致的预测归到标准条款 ID，位置未匹配的预测也计入精确率分母。"""
    tp = gold_count = predicted_count = 0
    for gold, predicted in documents:
        ids = {(clause["start"], clause["end"]): clause["id"] for clause in gold}
        expected = {(clause["id"], category) for clause in gold
                    for category in clause["labels"] if label is None or label == category}
        observed = set()
        for clause in predicted:
            position = (clause["start"], clause["end"])
            identifier = ids.get(position, position)
            observed.update((identifier, category) for category in clause["labels"] if label is None or label == category)
        tp += len(expected & observed)
        gold_count += len(expected)
        predicted_count += len(observed)
    recall = tp / gold_count if gold_count else 0.0
    return {
        "tp": tp, "gold": gold_count, "predicted": predicted_count,
        "precision": tp / predicted_count if predicted_count else 0.0,
        "recall": recall,
        "f1": 2 * tp / (gold_count + predicted_count) if gold_count + predicted_count else 0.0,
        "passes_recall_floor": gold_count > 0 and recall >= RECALL_FLOOR,
    }


def train_clause_classifier(documents, seed):
    """仅用训练条款拟合字符特征，独立判定七个类别。"""
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.multiclass import OneVsRestClassifier

    clauses = [clause for document in documents for clause in document["clauses"]]
    targets = [[int(label in clause["labels"]) for label in CLAUSE_LABELS] for clause in clauses]
    vectorizer = TfidfVectorizer(analyzer="char", ngram_range=(1, 3), sublinear_tf=True)
    features = vectorizer.fit_transform([clause["text"] for clause in clauses])
    classifier = OneVsRestClassifier(LogisticRegression(C=8.0, random_state=seed, max_iter=1000))
    classifier.fit(features, targets)
    return {
        "vocabulary": {term: int(index) for term, index in vectorizer.vocabulary_.items()},
        "idf": vectorizer.idf_.tolist(),
        "coefficients": [estimator.coef_[0].tolist() for estimator in classifier.estimators_],
        "intercepts": [float(estimator.intercept_[0]) for estimator in classifier.estimators_],
    }


class ClauseClassifier:
    """从 JSON 的词表和数值权重恢复分类器。"""

    def __init__(self, state):
        import numpy as np
        from sklearn.feature_extraction.text import TfidfVectorizer

        vocabulary = state["vocabulary"]
        idf = np.asarray(state["idf"], dtype=float)
        self.coefficients = np.asarray(state["coefficients"], dtype=float)
        self.intercepts = np.asarray(state["intercepts"], dtype=float)
        if (self.coefficients.shape != (len(CLAUSE_LABELS), len(vocabulary))
                or self.intercepts.shape != (len(CLAUSE_LABELS),)
                or idf.shape != (len(vocabulary),)
                or not all(np.isfinite(values).all() for values in (idf, self.coefficients, self.intercepts))):
            raise ValueError("条款分类器参数不匹配")
        self.vectorizer = TfidfVectorizer(
            vocabulary=vocabulary, analyzer="char", ngram_range=(1, 3), sublinear_tf=True,
        )
        self.vectorizer.idf_ = idf

    def predict_proba(self, rows):
        from scipy.special import expit

        return expit(self.vectorizer.transform(rows) @ self.coefficients.T + self.intercepts)


def clause_labeler(mode, classifier, threshold=0.5):
    from .rules import clause_labels

    if mode == "rules":
        return lambda rows: [{label: ["rule"] for label in clause_labels(row)} for row in rows]

    def classify(rows):
        probabilities = classifier.predict_proba(rows)
        result = []
        for row, scores in zip(rows, probabilities, strict=True):
            rules = set()
            if mode == "union":
                rules.update(clause_labels(row))
                rules.update(label for label, pattern in _SEMANTIC_CUES.items() if re.search(pattern, row))
            semantic = {label for label, score in zip(CLAUSE_LABELS, scores, strict=True) if score >= threshold}
            result.append({
                label: [source for source, hits in (("rule", rules), ("semantic", semantic)) if label in hits]
                for label in rules | semantic
            })
        return result

    if mode not in {"classifier", "union"}:
        raise ValueError("未知条款识别方法")
    return classify

# 扩展原规则的义务表达，线索在验证阶段按通用合同语义确定。
_SEMANTIC_CUES = {
    "PAYMENT": r"结清|报付|交租|划款|汇款|转账|到账|尾款|预付款|付款周期|缴纳|付清|给付|票据报销",
    "PERFORMANCE": r"运至|装卸|运抵|到货|派驻|投入运行|提供|启动.{0,14}(?:巡查|巡检|巡护)|完成.{0,12}(?:作业|工作|安装)|返还|移交",
    "ACCEPTANCE": r"查验|核验|核对|检查|签认|签章确认|试机.{0,24}(?:记录|签字)|(?:合格|确认)后.{0,6}(?:签字|使用)|质量.{0,6}(?:异议|符合)",
    "BREACH": r"扣减|扣款|扣除|补偿|滞纳|追偿|拒不|违背|违反约定|未按.{0,12}(?:约定|期限)|每.{0,4}按.{0,10}(?:扣|计)",
    "CONFIDENTIALITY": r"不得.{0,12}(?:外传|公开|转交|对外|传播|透露)|(?:禁止|严禁).{0,12}(?:公开|传播|外传|透露)|"
                       r"(?:仅供|仅可供|仅限).{0,12}(?:查阅|接触|使用)|(?:资料|记录|信息|图纸).{0,16}(?:专人|保管)",
    "TERMINATION": r"撤销|提前收回|退场|停止合作|退出.{0,8}(?:协议|合同|项目)|取消.{0,8}(?:委托|订单|合作)|不再.{0,8}(?:继续|履行)",
    "DISPUTE": r"法院|起诉|裁判|调解|协商.{0,5}(?:不成|未果)|司法|管辖",
}
