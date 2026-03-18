# Deploy To Render

## 1. Push the project to GitHub

From the project folder:

```bash
cd /Users/nuhcluv/Documents/Playground
git init
git add .
git commit -m "Prepare Trustpilot app for deployment"
```

Create an empty GitHub repository, then connect it:

```bash
git remote add origin YOUR_GITHUB_REPO_URL
git branch -M main
git push -u origin main
```

## 2. Create the Render service

1. Open [https://render.com/](https://render.com/)
2. Sign in
3. Click `New +`
4. Choose `Blueprint`
5. Connect your GitHub account
6. Select the repository with this project

Render will detect the `render.yaml` file and create the web service automatically.

## 3. Wait for the deploy

Render will run:

- `pip install -r requirements.txt`
- `python3 trustpilot_web_app.py --host 0.0.0.0 --port $PORT --no-browser`

When the deploy finishes, Render will show a public URL like:

```text
https://trustpilot-name-finder.onrender.com
```

## 4. Share the link

Send that URL to your colleagues. They will be able to open the web app in the browser.

## Notes

- The free Render plan can go to sleep after inactivity, so the first open may be slow.
- The app remains the same as your local version; only the hosting changes.
- If you update the code and push to GitHub again, Render can redeploy automatically.
