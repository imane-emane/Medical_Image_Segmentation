import numpy as np                          # array maths
import torch                                # deep learning library
import torch.nn as nn                       # layers
from PIL import Image                       # image loading and resizing

IMG_SIZE = 256                              # must be the same size used in training
IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)   # used only by the pretrained model
IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)    # used only by the pretrained model
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"             # GPU if available


class DoubleConv(nn.Module):                # basic U-Net block
    def __init__(self, cin, cout):
        super().__init__()
        self.block = nn.Sequential(
            nn.Conv2d(cin, cout, 3, padding=1, bias=False), nn.BatchNorm2d(cout), nn.ReLU(inplace=True),
            nn.Conv2d(cout, cout, 3, padding=1, bias=False), nn.BatchNorm2d(cout), nn.ReLU(inplace=True))

    def forward(self, x):
        return self.block(x)


class UNet(nn.Module):                      # U-Net trained from scratch
    def __init__(self, base=32):
        super().__init__()
        self.enc1 = DoubleConv(3, base)
        self.enc2 = DoubleConv(base, base * 2)
        self.enc3 = DoubleConv(base * 2, base * 4)
        self.enc4 = DoubleConv(base * 4, base * 8)
        self.bottleneck = DoubleConv(base * 8, base * 16)
        self.pool = nn.MaxPool2d(2)
        self.up4 = nn.ConvTranspose2d(base * 16, base * 8, 2, stride=2)
        self.dec4 = DoubleConv(base * 16, base * 8)
        self.up3 = nn.ConvTranspose2d(base * 8, base * 4, 2, stride=2)
        self.dec3 = DoubleConv(base * 8, base * 4)
        self.up2 = nn.ConvTranspose2d(base * 4, base * 2, 2, stride=2)
        self.dec2 = DoubleConv(base * 4, base * 2)
        self.up1 = nn.ConvTranspose2d(base * 2, base, 2, stride=2)
        self.dec1 = DoubleConv(base * 2, base)
        self.out = nn.Conv2d(base, 1, 1)

    def forward(self, x):
        e1 = self.enc1(x)
        e2 = self.enc2(self.pool(e1))
        e3 = self.enc3(self.pool(e2))
        e4 = self.enc4(self.pool(e3))
        b = self.bottleneck(self.pool(e4))
        d4 = self.dec4(torch.cat([self.up4(b), e4], dim=1))
        d3 = self.dec3(torch.cat([self.up3(d4), e3], dim=1))
        d2 = self.dec2(torch.cat([self.up2(d3), e2], dim=1))
        d1 = self.dec1(torch.cat([self.up1(d2), e1], dim=1))
        return self.out(d1)


def load_model(weights_path, kind="unet"):  # kind comes from final_model_info.json ("unet" or "resnet34")
    if kind == "unet":                      # U-Net from scratch
        model, normalize = UNet(base=32), False
    elif kind == "resnet34":                # pretrained-encoder U-Net (needs: pip install segmentation-models-pytorch)
        import segmentation_models_pytorch as smp
        model = smp.Unet(encoder_name="resnet34", encoder_weights=None, in_channels=3, classes=1)   # weights=None: our own file is loaded below, no download
        normalize = True                    # this model needs ImageNet normalisation
    else:
        raise ValueError("kind must be 'unet' or 'resnet34'")
    model.load_state_dict(torch.load(weights_path, map_location=DEVICE))   # load the trained weights
    model.to(DEVICE).eval()                 # move to device, switch to evaluation mode
    return model, normalize                 # the backend keeps both and passes normalize to predict_image


def mask_area(mask, mm_per_pixel=1.0):      # pixel count and area of a True/False mask
    pixels = int(mask.sum())                # number of mask pixels
    return pixels, pixels * (mm_per_pixel ** 2)   # area = pixels x (pixel size)^2


def predict_image(model, image_path, mm_per_pixel=1.0, thr=0.5, normalize=False):   # the function the backend calls
    img = Image.open(image_path).convert("RGB")      # load the uploaded image
    orig_size = img.size                    # (width, height) to resize the mask back
    x = np.asarray(img.resize((IMG_SIZE, IMG_SIZE), Image.BILINEAR), dtype=np.float32) / 255.0   # SAME preprocessing as training
    if normalize:                           # only for the pretrained model
        x = (x - IMAGENET_MEAN) / IMAGENET_STD       # ImageNet normalisation
    x = torch.from_numpy(np.ascontiguousarray(x, dtype=np.float32)).permute(2, 0, 1).unsqueeze(0).to(DEVICE)   # tensor, channels first, add batch dim
    with torch.no_grad():                   # no gradients at inference
        prob = torch.sigmoid(model(x))[0, 0].cpu().numpy()   # probabilities per pixel
    small = (prob > thr).astype(np.uint8) * 255      # threshold -> 0/255 mask at 256x256
    mask = np.asarray(Image.fromarray(small).resize(orig_size, Image.NEAREST)) > 127   # back to original size, True/False
    pixels, area = mask_area(mask, mm_per_pixel)     # measure at original resolution
    return mask, pixels, area               # mask, pixel count, area
