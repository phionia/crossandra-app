# ==============================================================================
# 半年に1回実行: FX LightGBM + Quantile モデル再学習スクリプト
# ==============================================================================
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from engine.crossandra_engine import train_and_save_fx_bundle

if __name__ == "__main__":
    train_and_save_fx_bundle(train_years=5)
