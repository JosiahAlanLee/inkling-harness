import sys, subprocess, numpy as np, torch, os
os.environ.setdefault('HF_HUB_OFFLINE', '1')
from transformers import AutoModel, Wav2Vec2FeatureExtractor
def dec(path, sr=24000, ss=30.0, t=10.0):
    b = subprocess.run(['ffmpeg', '-v', 'error', '-ss', str(ss), '-t', str(t), '-i', path, '-ac', '1', '-ar', str(sr), '-f', 'f32le', '-'], capture_output=True, check=True).stdout
    return np.frombuffer(b, np.float32).copy()
dev = 'cuda'; m = AutoModel.from_pretrained('m-a-p/MERT-v1-330M', trust_remote_code=True).to(dev).eval(); fe = Wav2Vec2FeatureExtractor.from_pretrained('m-a-p/MERT-v1-330M', trust_remote_code=True)
E = []
with torch.no_grad():
    for f in sys.argv[1:]:
        o = m(output_hidden_states=True, **fe(dec(f), sampling_rate=24000, return_tensors='pt').to(dev))
        h = torch.stack(o.hidden_states)[:, 0].mean(1)  # 25 x 1024, time-pooled per layer
        E.append(h)
E = torch.stack(E)  # N x 25 x 1024
for name, v in (('last layer', E[:, -1]), ('mean of layers 6-18', E[:, 6:19].mean(1))):
    v = torch.nn.functional.normalize(v - v.mean(0, keepdim=True), dim=-1)
    print(name, '\n', (v @ v.T).cpu().numpy().round(2))
print('checkpoint std of a projection weight:', float(dict(m.named_parameters())['encoder.layers.12.attention.q_proj.weight'].std()))
