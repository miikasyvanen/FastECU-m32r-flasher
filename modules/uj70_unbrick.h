#ifndef UJ70_UNBRICK_H
#define UJ70_UNBRICK_H

#include <QCloseEvent>
#include <QDateTime>
#include <QDebug>
#include <QDir>
#include <QEventLoop>
#include <QFile>
#include <QFileDialog>
#include <QFileInfo>
#include <QMessageBox>
#include <QProcess>
#include <QRegularExpression>
#include <QWidget>

#define STATUS_SUCCESS	0x00
#define STATUS_ERROR	0x01

// WA12212970WWW (M32170F4) does not answer on K-Line or CAN after a bad flash, so it is written over JTAG.
// This class only drives the Python scripts in ./scripts/uj70, which talk to a CH347 adapter.
class UJ70_Unbrick : public QWidget
{
    Q_OBJECT

public:
    explicit UJ70_Unbrick(QWidget *parent = nullptr);
    ~UJ70_Unbrick();

    bool unbrick_uj70();

private:
    const QString script_dir = "./scripts/uj70/";
    const int flash_size = 0x80000;

    QString python;
    QStringList python_args;
    QByteArray script_buffer;
    QString script_output;

    bool find_python();
    bool run_script(QString script, QStringList args);
    void read_script_output(QProcess *process);
    void handle_script_line(QString line);

protected:
    bool eventFilter(QObject *object, QEvent *event) override;

signals:
    QString get_filename_to_write();
    void set_filename_to_write(QString filename);
    void send_logwindow_message(QString, bool, bool);
    void set_progressbar_value(int);
};

#endif // UJ70_UNBRICK_H
