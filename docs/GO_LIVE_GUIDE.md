# GO LIVE GUIDE

1. Install systemd services:
   sudo cp deploy/booth-ai-backend.service /etc/systemd/system/
   sudo cp deploy/booth-ai-frontend.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now booth-ai-backend
   sudo systemctl enable --now booth-ai-frontend

2. Configure Nginx:
   sudo cp deploy/nginx-booth-ai.conf /etc/nginx/sites-available/booth-ai
   sudo ln -s /etc/nginx/sites-available/booth-ai /etc/nginx/sites-enabled/
   sudo nginx -t && sudo systemctl restart nginx

3. SSL:
   sudo certbot --nginx -d your-domain.com

4. Environment Variables:
   Populate all fields in the .env file in backend/ and frontend/ directories.
