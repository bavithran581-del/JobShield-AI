
import re


class JobClassifier:

    def __init__(self):
        self.fake_keywords = [
            "registration fee",
            "security deposit",
            "pay money",
            "processing fee",
            "no interview",
            "earn money instantly",
            "guaranteed income",
            "work from home",
            "urgent hiring",
            "no experience required",
            "send otp",
            "bank details",
            "whatsapp only"
        ]

        self.genuine_keywords = [
            "official website",
            "technical interview",
            "experience required",
            "job responsibilities",
            "qualification",
            "recruitment process",
            "company career"
        ]

    def train(self):
        # Initialize the classifier.
        return True

    def predict(self, job_text):

        text = str(job_text).lower()
        risk_score = 0
        reasons = []

        for keyword in self.fake_keywords:
            if keyword in text:
                risk_score += 15
                reasons.append(
                    "Suspicious keyword detected: " + keyword
                )

        for keyword in self.genuine_keywords:
            if keyword in text:
                risk_score -= 5

        if not re.search(r"https?://|www\.", text):
            risk_score += 10
            reasons.append("No website link provided.")

        risk_score = max(0, min(100, risk_score))

        if risk_score >= 40:
            result = "Fake Job"
        else:
            result = "Genuine Job"

        if not reasons:
            reasons.append(
                "No major suspicious keywords detected. "
                "Verify the employer independently."
            )

        return {
            "result": result,
            "risk_score": risk_score,
            "reasons": reasons
        }
