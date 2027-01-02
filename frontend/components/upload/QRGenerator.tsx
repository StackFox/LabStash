import { QRCodeSVG } from 'qrcode.react'

interface QRProps {
    uploadId: string;
}

const QRGenerator = ({ uploadId }: QRProps) => {
    const hostUrl = process.env.NEXT_PUBLIC_HOST_URL || (typeof window !== 'undefined' ? window.location.origin : '');
    const downloadUrl = `${hostUrl}/d/${uploadId}`;

    return (
        <div className="qr-wrapper">
            <QRCodeSVG
                value={downloadUrl}
                size={200}
                level="M"
                marginSize={2}
                role="img"
                aria-label="QR code for downloading uploaded files"
            />
            <p>Scan to download on your phone</p>
        </div>
    )
}

export default QRGenerator;
