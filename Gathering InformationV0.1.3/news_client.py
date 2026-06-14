import os
import requests
from datetime import datetime

class NewsClient:
    def __init__(self):
        # --- CONFIGURATION ---
        # Get your free key at newsapi.org and paste it here
        self.api_key = "YOUR_NEWSAPI_KEY_HERE" 
        
        # --- SENTIMENT KEYWORDS ---
        self.BULLISH_WORDS = ['surge', 'rally', 'gain', 'positive', 'bullish', 'high', 'growth', 'rise', 'strong', 'buy', 'outperform', 'upward']
        self.BEARISH_WORDS = ['crash', 'plunge', 'drop', 'negative', 'bearish', 'low', 'decline', 'fall', 'weak', 'sell', 'underperform', 'downward']

        current_dir = os.path.dirname(os.path.abspath(__file__))
        self.project_root = os.path.dirname(current_dir)
        self.base_data_folder = os.path.join(self.project_root, "Data", "Market Data")

    def analyze_sentiment(self, text):
        """Analyzes text and returns BULLISH, BEARISH, or NEUTRAL string."""
        text = text.lower()
        score = 0
        
        for word in self.BULLISH_WORDS:
            if word in text:
                score += 1
        
        for word in self.BEARISH_WORDS:
            if word in text:
                score -= 1
        
        if score > 0: return "BULLISH"
        if score < 0: return "BEARISH"
        return "NEUTRAL"

    def should_download_news(self, symbol):
        """H1 Logic: Only download if an hourly file doesn't exist."""
        news_folder = os.path.join(self.base_data_folder, symbol, "NewsAndContext")
        if not os.path.exists(news_folder):
            return True

        hour_prefix = datetime.now().strftime("%Y%m%d_%H")
        for file in os.listdir(news_folder):
            if hour_prefix in file:
                return False
        return True

    def get_latest_news(self, symbol):
        """Fetches news and saves sentiment-labeled text files."""
        if not self.should_download_news(symbol):
            return "SKIPPED"

        query = symbol.split('.')[0]
        url = f"https://newsapi.org/v2/everything?q={query}&sortBy=publishedAt&pageSize=5&apiKey={self.api_key}"

        try:
            response = requests.get(url, timeout=10)
            data = response.json()

            if data.get("status") == "ok":
                articles = data.get("articles", [])
                news_folder = os.path.join(self.base_data_folder, symbol, "NewsAndContext")
                os.makedirs(news_folder, exist_ok=True)
                
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                file_path = os.path.join(news_folder, f"News_{symbol}_{timestamp}.txt")

                sentiment_counts = {"BULLISH": 0, "BEARISH": 0, "NEUTRAL": 0}
                processed_articles = []

                for art in articles:
                    headline = art['title']
                    sentiment = self.analyze_sentiment(headline)
                    
                    sentiment_counts[sentiment] += 1
                    processed_articles.append(
                        f"SENTIMENT: {sentiment}\n"
                        f"HEADLINE: {headline}\n"
                        f"SOURCE: {art['source']['name']}\n"
                        f"LINK: {art['url']}\n"
                    )

                # Determine overall bias string
                overall_bias = "NEUTRAL"
                if sentiment_counts["BULLISH"] > sentiment_counts["BEARISH"]:
                    overall_bias = "BULLISH"
                elif sentiment_counts["BEARISH"] > sentiment_counts["BULLISH"]:
                    overall_bias = "BEARISH"

                # Write clean text report
                with open(file_path, "w", encoding="utf-8") as f:
                    f.write(f"=== {symbol} NEWS & CONTEXT REPORT ===\n")
                    f.write(f"OVERALL BIAS: {overall_bias}\n")
                    f.write(f"TIMESTAMP: {datetime.now()}\n")
                    f.write("-" * 40 + "\n\n")
                    
                    for art_text in processed_articles:
                        f.write(art_text)
                        f.write("." * 40 + "\n")
                
                return file_path
            return None
        except Exception:
            return None