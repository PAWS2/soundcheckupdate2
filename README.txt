SOUND CHECK
===========
Spectrum, EQ advice, feedback detection, level meters, room check and saved sounds
for Behringer/Midas X Air mixers (XR12, XR16, XR18, X18, MR12, MR18).
It only reads from the mixer unless you tick "Allow changes" in the page.

TRY THE DEMO WITHOUT PYTHON
  Double-click SoundCheck-Demo.html. It opens in your browser, needs no install and no internet,
  and uses simulated audio and a simulated mixer. Saved sounds stay in that browser.

TRY THE DEMO WITH PYTHON (no mixer needed)
  pip3 install numpy sounddevice
  python3 demo.py          (Mac: you can also double-click demo.command)
Then open the address it prints, for example http://127.0.0.1:8765

IPHONE AND IPAD
  The mixer cannot be reached directly from an iPhone or iPad, so the Mac does the work and the
  phone or iPad is a touch screen for it:
    1. Start the Mac app (or python3 soundcheck.py ...) and answer y to "Use an iPhone or iPad too?"
       (from the command line add --lan).
    2. Put the iPhone or iPad on the same Wi-Fi as the Mac.
    3. Open the longer address it prints (it ends in ?k=...) in Safari.
    4. Optional: Share > Add to Home Screen, and it opens full screen like an app.
  The sound card and microphone stay on the Mac. The page is laid out for touch.

  Demo for iPhone or iPad with no Mac: publish the demo website (see below), open its address
  in Safari, and Share > Add to Home Screen.

PUBLISH THE DEMO AS A WEBSITE (GitHub Pages)
  1. Repo Settings > Pages > Build and deployment > Source: GitHub Actions.
  2. Actions tab > Publish demo website > Run workflow.
  3. The address appears in the run, usually https://YOURNAME.github.io/YOURREPO/

NATIVE IPHONE AND IPAD APP (Xcode)
  See ios/README-iOS.md. It talks to the mixer directly and needs a Mac with Xcode to build.
  The workflow ios-build.yml checks on GitHub that it compiles.

USE IT WITH A MIXER
  python3 soundcheck.py 192.168.1.50 XR18      (mixer IP, then model)
  Or run mac_app.py and answer the three questions.
  Add --lan to use an iPhone or iPad on the same Wi-Fi.

BUILD THE MAC APP ON GITHUB
  1. Put the whole folder in your repo. The workflow must be at
     .github/workflows/build-mac.yml (with the dot) on your main branch.
  2. Actions tab > Build Mac app > Run workflow.
  3. Download SoundCheck-AppleSilicon (M1 and newer) or SoundCheck-Intel.
  4. The app is not signed. Open System Settings > Privacy & Security > Open Anyway,
     and allow Local Network and microphone access for Terminal.

FILES
  SoundCheck-Demo.html  the demo for any browser, no Python
  soundcheck.py         the app and its page
  stagehand_mixer.py    mixer connection, listening and analysis
  mac_app.py            asks the three questions, then starts the app
  demo.py, demo.command start in demo mode
  build_demo.py, demo_sim.js  make the demo page from soundcheck.py
  ios/                  the Xcode project for iPhone and iPad
  .github/workflows/    build-mac.yml (Mac app), pages.yml (demo website), ios-build.yml (iOS check)

QUICK SOUND CHECK WITH A MICROPHONE (no mixer)
- Mac app: when it asks for the mixer IP address, type  mic  and press Return. Then press "Listen with this device's mic".
  It listens through this Mac's microphone (or the browser's chosen microphone) and shows the graph, ringing and EQ advice.
  Nothing is sent to a mixer. Changes are switched off in this mode.
- With a mixer connected the button is still there: it uses the microphone of the device you are looking at, instead of the mixer.
- iPhone/iPad in Safari through the Mac app: Safari blocks the phone's microphone on plain http addresses, so the button
  falls back to the Mac's microphone. To use the phone's own microphone use the iPhone/iPad app (button "Listen with this device's mic").
- Allow the microphone when the browser or macOS asks. On the Mac: System Settings > Privacy & Security > Microphone.

USB MICROPHONES
- Plug the USB mic in, then open the microphone list next to the red/grey mic button and pick it. The list updates by itself when you plug something in or out (it may show only after you allow the microphone once).
- A USB audio interface with several inputs: pick it in the first list (audio input) and choose the Input number, then press Check this channel.
