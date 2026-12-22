# keycourier (anahtarla)

*[English](README.md)*

Yapay zekâ ajanının API anahtarlarını **görmeden kullanmasını** sağlar.

Claude Code, Codex, Gemini CLI gibi bir ajanla çalışıyorsunuz. Ajanın bir API'yi
çağırmak, bir siteyi yayına almak ya da bir betik çalıştırmak için anahtara
ihtiyacı var. Ama anahtarın sohbete, ajanın kayıtlarına ya da bir commit'e
düşmesini istemiyorsunuz. Araç anahtarı dosyadan alıp ajanın önünden geçirmeden
programa götürür.

Araç iki adla kurulur: `keycourier` ve Türkçe adı `anahtarla`. İkisi aynı
komuttur. Bu sayfada Türkçe adı ve Türkçe seçenekleri kullanıyoruz.

```sh
anahtarla -f ~/proje/.env -a OPENAI_API_KEY -- python betik.py
```

- Ajan yalnız anahtarların **adlarını** görür, değerlerini görmez (`--liste`).
- Programa yalnız adı verilen anahtar gider.
- Program değeri ekrana basarsa çıktıda `***OPENAI_API_KEY***` görünür.
- Yanlış ad ya da olmayan dosya gibi hatalarda ajan ne yapması gerektiğini
  söyleyen bir ipucu alır. Hatalar kayda geçer, ajanların nerede takıldığını
  sonradan görebilirsiniz.

Küçük bir Python paketi, başka hiçbir şeye ihtiyaç duymaz. Kendi
bilgisayarlarımız için yazdık ve her gün kullanıyoruz. Olduğu gibi paylaşıyoruz:
destek sözü vermiyoruz, ama öneri ve katkılara açığız.

## Kurulum

Python 3.10 ya da daha yenisi gerekir.

```sh
pipx install git+https://github.com/atahan150/keycourier
```

Linux'ta her gün kullanılıyor. macOS ve Windows her değişiklikte otomatik
denemelerden geçiyor ama gerçek kullanımı az; sorun görürseniz yazın.

## Kullanım

```sh
anahtarla -f .env --liste                   # adlar ve açıklamalar, değer yok
anahtarla -f .env -a API_KEY -- npm run deploy
anahtarla -- ./calistir.sh                   # .env, .env.local, .secrets/*.env dosyalarını kendisi bulur
```

Her projede kullandığınız ortak anahtarlar için bir kasa klasörü var:

```sh
anahtarla --kaydet openai OPENAI_API_KEY "kişisel hesap"   # panodaki anahtarı kaydeder
anahtarla -k                                               # servisleri listeler
anahtarla -k openai -a OPENAI_API_KEY -- python betik.py
```

Anahtar panodan okunur, sohbete yapıştırmanız ya da komut satırına yazmanız
gerekmez.

Google servis hesabı anahtarı gibi bir JSON anahtar dosyasını servis klasörüne
olduğu gibi koyabilirsiniz. Dosya adından gelen tek bir değer olarak verilir
(`service-account.json` -> `SERVICE_ACCOUNT_JSON`); içindeki alanlar (özel
anahtar...) da çıktıda gizlenir. Program dosya yolu değil JSON metnini alır, bu
yüzden değişkenden okunmalıdır (Python'da
`Credentials.from_service_account_info(json.loads(os.environ["SERVICE_ACCOUNT_JSON"]))`);
dosya yolu bekleyen `GOOGLE_APPLICATION_CREDENTIALS` bununla çalışmaz.

Anahtarı kasa yerine bir projenin kendi dosyasına eklemek için:

```sh
anahtarla --kaydet --dosya ~/proje/.env STRIPE_KEY "deneme hesabı"
```

Dosyadaki öteki satırlara dokunulmaz. Anahtar git'e açık metin olarak gidecekse
(dosya git tarafından yok sayılmıyor ve transcrypt, git-crypt gibi bir filtreyle
şifrelenmiyorsa) yine kaydedilir ama bir uyarı görürsünüz. Kilidi açılmamış
(hâlâ şifreli) ya da sops ile yönetilen bir dosyaya yazmaz.

Aynı adda farklı bir değer zaten varsa hiçbir şey değişmez. Eski ve yeni
değerin uzunluğu ve kısa bir parmak izi gösterilir; böylece anahtarı görmeden
ikisinin aynı olup olmadığını anlarsınız. Değiştirmek için `--uzerine-yaz`.

Sorun bildirme: `anahtarla --bildir "ne denedim, ne oldu"`, kayıtları görmek
için `anahtarla --bildirimler 30`.

Kişinin okuduğu yazılar (kurulum, anahtar kaydetme) bilgisayarın dili Türkçeyse
Türkçe çıkar. Ajanın okuduğu yazılar İngilizcedir. Seçmek için
`KEYCOURIER_LANG=tr` ya da `KEYCOURIER_LANG=en`.

## Güncelleme

```sh
pipx install --force git+https://github.com/atahan150/keycourier
anahtarla --kur
```

İkinci komut önemli: paketi güncellemek ajanların okuduğu kuralı ve beceriyi
güncellemez, `--kur` onları tazeler (zaten yapılmış ayarlar korunur). Kurulu
sürümü `anahtarla --surum` gösterir. Yeni sürümlerden haberdar olmak için
GitHub'da **Watch → Custom → Releases** seçin.

## Ajanlara tanıtmak

Ajan aracın varlığını bilmezse `.env` dosyalarını açmaya devam eder. Tek komut:

```sh
anahtarla --kur
```

Bilgisayardaki Claude Code, Codex ve Gemini / Antigravity'yi bulur, neyi
değiştireceğini gösterir ve ancak siz onaylayınca yazar:

1. Her ajanın ana talimat dosyasına kısa, her zaman geçerli bir kural.
2. Ayrıntılı kullanım için keycourier becerisi (skill). Beceriler yalnız ajan
   gerekli gördüğünde okunduğu için 1. adımdaki kısa kural da gerekir.
3. Claude Code için `.env`, `.env.local`, `.env.production` gibi anahtar
   dosyalarını, `.secrets/` ve kasa klasörünü okumayı engelleyen ayar (önce
   ayar dosyasının yedeği alınır). Örnek dosyalar (`.env.example`,
   `.env.sample`, `.env.template`) okunabilir kalır. Codex ve Gemini'de bunun
   basit bir karşılığı yok; onlarda koruma kural ve beceridir.

Geri almak için: `anahtarla --kur --kaldir`.

## Sınırları

- Anahtar çalışan programın içinde durur. Ajan **bilerek** değeri tersine
  çevirip, parçalayıp ya da bir dosyaya yazıp gösteren bir komut kurarsa
  değeri görebilir. Gizleme kazara sızıntıyı önler, kasıtlı bir girişimi
  önlemez. Asıl korumayı ajanın talimatındaki kural sağlar.
- Claude Code'daki okuma engeli dosya okuma aracını kapsar; ajan kabuk üzerinden
  `cat .env` denemeye kalkarsa onu kural durdurur.
- Engel bilinen anahtar dosyası adlarını kapsar. Alışılmadık adlı bir anahtar
  dosyasını (örneğin `.env.yedek`) yalnız kural korur.
- 6 karakterden kısa değerler gizlenmez.
- Windows'ta kasa klasörünün dosya izinleri araç tarafından kısıtlanmaz.

Daha sıkı bir koruma gerekiyorsa anahtarı ajanın hiç görmediği, istek
internete çıkarken aradaki bir aracının anahtarı eklediği araçlara bakın
(örneğin Infisical Agent Vault).

Tüm Türkçe seçenekler: `--liste`, `--ez`, `--bildir`, `--bildirimler`,
`--kaydet` (`--dosya`, `--uzerine-yaz` ile), `--kur` (`--evet`,
`--kaldir` ile), `--surum`. `anahtarla-kaydet` komutu da
`keycourier-save` ile aynıdır.

## Lisans

MIT
