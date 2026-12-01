# Free demo deployment

| Part | Host | URL |
| :--- | :--- | :--- |
| Frontend (dashboard + mock pharmacy portal) | Vercel Hobby | `https://<project>.vercel.app` |
| Backend, Postgres, Redis, HAPI FHIR, n8n | Oracle Cloud Always Free VM (Ampere A1, 4 OCPU / 24 GB) | `https://api.<DOMAIN>`, `https://n8n.<DOMAIN>` |

Synthetic data only: none of these free tiers sign a HIPAA BAA.

## 1. Oracle VM

1. Create an instance: **Ubuntu 24.04**, shape **VM.Standard.A1.Flex** (4 OCPU, 24 GB), 100 GB boot volume, and add your SSH public key.
   If you see "Out of capacity", try another availability domain or retry later.
2. Networking → the VCN's default Security List → add Ingress rules for TCP **80** and **443** from `0.0.0.0/0`.
3. On the VM:

```bash
# Oracle's Ubuntu images block everything except 22 in iptables
sudo iptables -I INPUT 6 -p tcp -m multiport --dports 80,443 -m state --state NEW -j ACCEPT
sudo netfilter-persistent save

curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER && newgrp docker

git clone https://github.com/myaiprojects03/hippa-clinical-automation.git hipaa && cd hipaa
cp .env.example .env   # then edit, see below
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```

`.env` values specific to the server:

```
DOMAIN=<ip-with-dashes>.sslip.io          # e.g. 129-146-1-2.sslip.io, no DNS setup needed
FRONTEND_URL=https://<project>.vercel.app
POSTGRES_PASSWORD=<new random password>   # also update DATABASE_URL to match
PHI_AES256_KEY=<new key>
```

Caddy gets HTTPS certificates automatically. Check: `curl https://api.<DOMAIN>/health`.

## 2. n8n

Open `https://n8n.<DOMAIN>`, create the owner account, then import and activate the workflows:

```bash
for f in n8n/workflows/*.json; do
  docker cp "$f" hipaa-n8n:/tmp/ && docker exec hipaa-n8n n8n import:workflow --input=/tmp/$(basename "$f")
done
```

Activate each workflow in the editor. Public webhooks are `https://n8n.<DOMAIN>/webhook/...`.

## 3. Vercel

Import the GitHub repo in Vercel → **Root Directory** `frontend` → env var
`NEXT_PUBLIC_API_URL=https://api.<DOMAIN>` → Deploy. If the Vercel URL changes, update `FRONTEND_URL` in the server `.env` and run `docker compose ... up -d backend`.

## Updating

```bash
git pull && docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```
